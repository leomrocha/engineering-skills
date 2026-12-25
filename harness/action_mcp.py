"""MCP adapter for requests already prepared by a trusted local operator."""

import json
import sys
from . import components, operations
from .policy import resolve
from .state import require


def serve(store):
    tools = []
    for action in ("inspect", "execute", "status", "cancel", "resume", "summary"):
        args = {} if action == "inspect" else {"request_id": {"type": "string"}}
        required = list(args)
        if action in ("execute", "resume"):
            args["response_mode"] = {"type": "string", "enum": ["compact", "full"]}
        tools.append(
            dict(
                name="eng_sk_" + action,
                description="Engineering job " + action + " in the operator journal.",
                inputSchema=dict(
                    type="object",
                    properties=args,
                    required=required,
                    additionalProperties=False,
                ),
                annotations=dict(
                    readOnlyHint=action in ("status", "inspect", "summary"),
                    openWorldHint=False,
                ),
            )
        )
    initialized = ready = False
    for line in sys.stdin:
        ident = None
        action = request_id = None
        try:
            try:
                event = json.loads(line)
            except RecursionError:
                raise ValueError("The request nests too many levels.") from None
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
                active = components.effective(store, store.snapshot(), "mcp", components.ACTIONS)
                result = dict(tools=tools if active else [])
            elif method == "tools/call":
                require(components.effective(store, store.snapshot(), "mcp", components.ACTIONS),
                        "engineering-actions MCP is disabled")
                name = event["params"]["name"]
                args = event["params"].get("arguments", {})
                require(name in [t["name"] for t in tools], "unknown operation")
                action = name.removeprefix("eng_sk_")
                if action == "inspect":
                    require(args == {}, "unexpected arguments")
                    state = store.snapshot()
                    value = dict(policy=resolve(store, state), active=state["active"])
                else:
                    allowed = (
                        {"request_id", "response_mode"}
                        if action in ("execute", "resume")
                        else {"request_id"}
                    )
                    require(
                        "request_id" in args and args.keys() <= allowed,
                        "invalid action arguments",
                    )
                    mode = args.get("response_mode", "full")
                    require(mode in ("compact", "full"), "unknown response mode")
                    key = args["request_id"]
                    request_id = key
                    if action in ("execute", "resume"):
                        value = operations.continue_goal(
                            store, key, resume=action == "resume", via_mcp=True)
                    else:
                        value = operations.job_action(
                            store, "status" if action == "summary" else action, key,
                            via_mcp=action in {"summary", "status"}
                        )
                    if (mode == "compact" or action == "summary") and "operation" in value:
                        value = operations.compact_job(value)
                value = operations.expose_conflict_notice(value)
                notices = ([value["conflict_notice"]] if value.get("conflict_notice") else [])
                notices.extend(item.get("notice", "") for item in value.get("conflict_notices", [])
                               if item.get("notice"))
                text_payload = "\n\n".join(notices + [json.dumps(value)])
                result = dict(
                    content=[dict(type="text", text=text_payload)],
                    structuredContent=value,
                    isError=operations.lacks_result(value) or action in ("execute", "resume") and bool(value.get("open_effects")),
                )
            else:
                raise ValueError("unknown method")
            response = dict(jsonrpc="2.0", id=ident, result=result)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            diagnostic = operations.safe_failure(exc, operation=action, request_id=request_id)
            response = dict(jsonrpc="2.0", id=ident,
                            error=dict(code=-32602, message=diagnostic["reason"], data=diagnostic))
        print(json.dumps(response), flush=True)

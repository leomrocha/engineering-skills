"""MCP adapter for requests already prepared by a trusted local operator."""

import json
import sys
from . import components, interface, operations
from .state import require


_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18")


def serve(store):
    initialized = ready = False
    binding_pin = None
    allows_bound_effects = False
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
                params = event.get("params", {})
                require(isinstance(params, dict), "initialize parameters must be an object")
                requested = params.get("protocolVersion")
                require(requested is None or isinstance(requested, str), "initialize protocol version must be text")
                binding_state, initial_pin = interface.contract_binding(store)
                result = dict(
                    protocolVersion=requested if requested in _PROTOCOLS else _PROTOCOLS[-1],
                    capabilities={"tools": {}, "experimental": {"engineering_skills": interface.runtime_contract(binding_state=binding_state)}},
                    serverInfo={"name": "engineering-actions", "version": "1"},
                )
                if not initialized:
                    binding_pin = initial_pin
                    allows_bound_effects = binding_state in ("unbound", "contract_pinned")
                initialized = True
            elif method == "ping":
                result = {}
            elif not ready:
                raise ValueError("initialize first")
            elif method == "tools/list":
                active = components.effective(store, store.snapshot(), "mcp", components.ACTIONS)
                result = dict(tools=interface.tool_list(store=store) if active else [])
            elif method == "tools/call":
                require(components.effective(store, store.snapshot(), "mcp", components.ACTIONS),
                        "engineering-actions MCP is disabled")
                action = interface.tool_operation(event["params"]["name"])
                contract = interface.find(action)
                effect = interface.form(contract, "action_service").get("effect", contract.get("effect"))
                if effect != "read":
                    require(allows_bound_effects, "initial project action binding unavailable; open the selected runtime before an effect")
                    require(interface.current_contract(),
                            "loaded action contract differs; restart the scoped reader before a write or dispatch")
                    if binding_pin is not None:
                        require(interface.contract_binding(store)[1] == binding_pin,
                                "project action binding changed; restart the scoped reader before a write or dispatch")
                args = event["params"].get("arguments")
                if type(args) is dict and type(args.get("request_id")) is str:
                    request_id = args["request_id"]
                value = interface.call(store, action, args, side="action_service")
                notices = ([value["conflict_notice"]] if value.get("conflict_notice") else [])
                notices.extend(item.get("notice", "") for item in value.get("conflict_notices", [])
                               if item.get("notice"))
                text_payload = "\n\n".join(notices + [json.dumps(value)])
                result = dict(
                    content=[dict(type="text", text=text_payload)],
                    structuredContent=value,
                    isError=interface.failed(action, value),
                )
            else:
                raise ValueError("unknown method")
            response = dict(jsonrpc="2.0", id=ident, result=result)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            diagnostic = operations.safe_failure(exc, operation=action, request_id=request_id)
            response = dict(jsonrpc="2.0", id=ident,
                            error=dict(code=-32602, message=diagnostic["reason"], data=diagnostic))
        print(json.dumps(response), flush=True)

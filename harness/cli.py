"""Operator entry point for the engineering harness."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
from . import (action_mcp, commands as catalogue, components, dispatch, local_models, operations, policy, providers,
               registry)
from .state import Store, require, text, unique_object


def reference_count(value):
    """Read the option --limit of recall. `recall_page` checks the range of the number."""
    try:
        return value if value == "all" else int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"limit must be a positive number or all, not {value!r}") from None


def system_status(store, state):
    effective = policy.resolve(store, state)
    settings = ("harness", "llm", "vpn", "location")
    service_observations = {}
    for key, service in state["services"].items():
        enabled, available = service.get("enabled"), service.get("available")
        service_observations[key] = {
            "enabled": enabled if type(enabled) is bool else "UNKNOWN",
            "declared_available": available if type(available) is bool else "UNKNOWN",
            "observed": "UNKNOWN",
        }
    from installers.native.component_controls import observed_hook, observed_session_hook

    hook = components.describe(store, state, "hook")["entries"][0]
    hook["registration"] = observed_hook(store)
    session_hook = components.describe(store, state, "hook", components.SESSION_HOOK)["entries"][0]
    session_hook.update(observed_session_hook(store, state))
    mcp = components.describe(store, state, "mcp")["entries"]
    skill_status = components.describe(store, state, "skills")
    skills = skill_status["entries"]
    registry_errors = skill_status["registry_errors"]
    skill_registry = "BLOCKED" if registry_errors else "AVAILABLE"
    conflicts = []
    for conflict in state.get("conflict_events", {}).values():
        if conflict.get("session") != store.session:
            continue
        events = [event for event in state.get("decision_events", {}).values()
                  if event.get("record", {}).get("conflict_id") == conflict["id"]]
        acknowledged = any(event.get("record", {}).get("action") == "acknowledge" for event in events)
        job = state.get("jobs", {}).get(conflict.get("request_id"))
        projection = operations.current_job_conflict(store, state, job) if job else None
        conflicts.append(dict(id=conflict["id"], request_id=conflict.get("request_id"),
                              alternatives=[dict(sources=[source.get("id") for source in row.get("sources", [])])
                                            for row in conflict.get("alternatives", [])],
                              acknowledged=acknowledged,
                              notice=operations.conflict_notice(projection, job) if projection else None,
                              status_command=f'eng_sk status {conflict.get("request_id")} --detail task'))
    return dict(
        project=store.project.name,
        scope="session" if store.session else "project",
        preferences={
            "project": {key: state["preferences"][key] for key in settings if key in state["preferences"]},
            "session": {key: value for key, value in state["sessions"].get(store.session, {}).items()
                        if key in settings},
        },
        effective={key: effective[key] for key in (*settings, "locations")},
        restrictions=[
            {"rule": item["rule"],
             "source": "system policy" if item["source"] == "/etc/engineering-skills/policy.json"
             else "project policy" if Path(item["source"]).name == "policy.json"
             else "project or ancestor instructions",
             "path": source_path(store, item["source"]),
             **{key: item[key] for key in ("state", "text") if key in item}}
            for item in effective["restrictions"]
        ],
        handlers={"terminal": "ACTIVE", "prompt_hook": prompt_hook_state(hook),
                  "skills": skills, "skill_registry": skill_registry,
                  "skill_registry_errors": registry_errors, "mcp": mcp, "hook": hook, "session_hook": session_hook},
        disabled={**{key: [item_id for item_id, item in state[key].items() if item.get("enabled") is False]
                     for key in ("providers", "services", "models")},
                  "skills": [row["id"] for row in skills if not row["effective"]],
                  "mcp": [row["id"] for row in mcp if not row["effective"]],
                  "hook": [row["id"] for row in (hook, session_hook)
                           if not row["effective"] or row.get("effective_permission") is False]},
        active_readers=state["active"],
        service_observations=service_observations,
        conflict_notices=conflicts,
    )


def source_path(store, name):
    """The path of a rule source: relative inside the project, absolute outside it."""
    path = Path(name)
    return path.relative_to(store.project).as_posix() if path.is_relative_to(store.project) else str(path)


def prompt_hook_state(hook):
    """The mode of a registered prompt hook. A configured mode without a known registration routes no prompt."""
    return {"attached": hook["mode"], "detached": "not registered"}.get(
        hook["registration"], f"UNKNOWN (configured: {hook['mode']})")


def apply_command(store, state, command, record):
    group, action, key = command.family, command.action, command.argument
    if command.handler == "policy":
        return policy.change(store, state, group, action)
    if command.handler == "registry":
        return providers.catalogue(state, group, action, key, record)
    if command.handler == "usage":
        return dispatch.usage(state)
    if command.handler in ("routing", "refresh"):
        effective = policy.resolve(store, state)
        routes = {k: providers.eligibility(state, effective, k) for k in state["models"]}
        if command.handler == "refresh":
            previous = state.get("availability", {})
            current = {k: r["exclusions"] for k, r in routes.items()}
            state["availability"] = current
            return dict(changed=[k for k in current if previous.get(k) != current[k]], routes=routes)
        return routes
    if command.handler == "local_model":
        # A preview: control() makes the change, because an activation can install a library or download a model.
        return dict(option=group, requested=action, argument=key, settings=local_models.settings())
    raise ValueError("missing command handler")


def control(store, command, record=None, *, preview_revision=None):
    command = catalogue.parse(command)
    require(record is None or command.accepts_record, "this command accepts no registration record")
    if command.host:
        from installers.native.component_controls import preview

        return preview(store, command)
    if command.handler == "help":
        return catalogue.help_result(command.argument)
    if command.handler == "system_status":
        return system_status(store, store.snapshot())
    if command.handler == "component" and command.effect == "read":
        key = None if command.action == "list" else components.preference_key(command)
        result = components.describe(store, store.snapshot(), command.family, key)
        if command.family == "hook" and result["entries"]:
            from installers.native.component_controls import observed_hook, observed_session_hook

            if key == components.SESSION_HOOK:
                result["entries"][0].update(observed_session_hook(store))
            else:
                result["entries"][0]["registration"] = observed_hook(store)
        return result
    if command.handler == "plan":
        return plan_request(store, command.argument)
    if command.handler == "local_model":
        return local_models.control(command.family, command.action, command.argument)
    if command.effect == "read" or (command.accepts_record and record is None):
        return apply_command(store, store.snapshot(), command, record)
    with store.transaction() as state:
        if preview_revision is not None:
            require(components.preview_revision(store, state, command) == preview_revision, "command preview expired")
        if command.handler == "component":
            return components.change(store, state, command)
        return apply_command(store, state, command, record)


def menu_state(name, status):
    if name in status["effective"]:
        return str(status["effective"][name]).lower()
    if name in local_models.OPTIONS:
        return "on" if local_models.settings()[name] else "off"
    if name == "hook":
        return status["handlers"]["prompt_hook"]
    if name in ("skills", "mcp"):
        return f'{len(status["disabled"][name])} disabled'
    if name == "plan":
        return "Use the terminal planning command for a case or planning record."
    if name in ("providers", "services", "models"):
        return f'{len(status["disabled"][name])} disabled'
    return "Available"


def handoff_receipt(command, scope, value, *, outcome=None):
    """Project a local result onto fields that an operator can share manually."""
    family, action = command.family, command.action
    requested = effective = "UNKNOWN"
    reason = None
    status = outcome or value.get("status", "RECORDED")
    if command.host:
        requested = action
        effective = value.get("configured", "UNKNOWN")
    elif command.handler == "component" and value.get("entries"):
        entry = value["entries"][0]
        requested, effective = entry["requested"], entry["effective"]
        reason = entry.get("restriction")
        if outcome is None and status == "OK":
            status = "RESTRICTED" if requested != effective else "RECORDED"
    elif command.handler == "policy" and "policy" in value:
        key = "location" if action in {"host", "local", "any"} else family
        effective = value["policy"][key]
        # A stop asks for no change of the permission.
        requested = action if key == "location" else effective if action == "stop" else action == "on"
        limited = key == "location" and not (set(value["policy"]["locations"]) >= {"local", "host", "lan", "external"}
                                             if action == "any" else action in value["policy"]["locations"])
        restriction = {"harness": "require_harness", "llm": "deny_llm", "vpn": "require_vpn"}.get(family)
        if requested != effective or limited:
            if limited:
                effective = "restricted"
            if outcome is None:
                status = "RESTRICTED"
            if any(row["rule"] == restriction for row in value["policy"]["restrictions"]):
                reason = "mandatory policy"
            else:
                reason = "effective project policy"
    elif command.handler == "local_model":
        requested = command.argument or action == "on"
        effective = value["settings"].get(action if command.argument else family)
    elif command.handler == "registry":
        requested, effective = ("remove", "removed") if action == "remove" else (action == "enable",) * 2
    elif family == "refresh":
        requested = "refresh availability"
        effective = "refreshed"
    if outcome in {"CANCELLED", "PREVIEW"}:
        effective = "UNKNOWN" if outcome == "CANCELLED" else effective
    session_hook = family == "hook" and command.argument == components.SESSION_HOOK
    selection = "hook session" if session_hook else family
    recovery = "/eng_sk_hook session status" if session_hook else catalogue.FAMILIES[family]["recovery"]
    return dict(action=f"{selection} {action}", scope=scope, outcome=status, requested=requested,
                effective=effective, policy_reason=reason, recovery=recovery)


def confirm_host(preview, apply, command=None):
    print(json.dumps(preview, ensure_ascii=False))
    if preview["status"] != "PREVIEW":
        return
    approval = preview["approval"]
    challenge = f'apply {approval[:12]} {secrets.token_hex(4)}'
    if input(f"Type {challenge} to confirm this host change: ") == challenge:
        result = apply(approval)
        print(json.dumps(result, ensure_ascii=False))
        if command is not None:
            print(json.dumps(handoff_receipt(command, "project", result), ensure_ascii=False))


def conflict_menu_action(store, state):
    conflicts = [item for item in state.get("conflict_events", {}).values()
                 if item.get("session") == store.session]
    pending = []
    for item in conflicts:
        decisions = [event for event in state.get("decision_events", {}).values()
                     if event.get("record", {}).get("conflict_id") == item["id"]]
        if not any(event.get("record", {}).get("action") == "acknowledge" for event in decisions):
            pending.append((item, decisions))
    if not pending:
        print("No unacknowledged receipt conflict notices.")
    for item, _ in pending:
        print(json.dumps(dict(id=item["id"], request_id=item.get("request_id"),
                              alternatives=item.get("alternatives", []),
                              status_command=f'eng_sk status {item.get("request_id")} --detail task'),
                         ensure_ascii=False))
    raw = input("Conflict ID, or paste one owner decision JSON record (goal, preference or rule allowed): ").strip()
    if raw.startswith("{"):
        record = json.loads(raw)
    else:
        require(pending, "paste a goal, preference or rule JSON record when no conflict notice is pending")
        item, decisions = next(((item, decisions) for item, decisions in pending if item["id"] == raw), (None, None))
        require(item is not None, "unknown or already acknowledged conflict ID")
        active = [event for event in decisions if event["record"].get("action") not in {"acknowledge", "withdraw"}]
        previous = max(active, key=lambda event: event["sequence"])["record"]["event_id"] if active else None
        action = input("Action: select, correct, limit, require_decision, withdraw, acknowledge: ").strip()
        record = dict(event_id="owner-" + secrets.token_hex(8), action=action, conflict_id=item["id"],
                      comparison_fingerprint=item["fingerprint"], previous_decision_id=previous)
        if action in {"select", "correct", "limit"}:
            for index, alternative in enumerate(item.get("alternatives", []), 1):
                print(f'{index}: sources={[source["id"] for source in alternative.get("sources", [])]} '
                      f'differences={alternative.get("outcome")}')
            selection = input("Alternative number, source ID or outcome digest (blank leaves unresolved): ").strip()
            if selection.isdecimal() and 1 <= int(selection) <= len(item.get("alternatives", [])):
                selection = item["alternatives"][int(selection) - 1]["outcome_digest"]
            record["selection"] = selection or None
        if action == "limit":
            record["continuation_limit"] = input("Continuation limit: draft, through_stage, or to_goal: ").strip()
            if record["continuation_limit"] == "through_stage":
                record["endpoint_stage_id"] = input("Recorded route endpoint stage ID: ").strip()
        require(action in {"select", "correct", "limit", "require_decision", "withdraw", "acknowledge",
                           "preference", "rule_approve", "rule_withdraw", "goal", "select_option", "outcome"}, "unsupported owner action")
    print("Proposed local decision:", json.dumps(record, ensure_ascii=False))
    if input("Type `confirm` to record this decision: ") == "confirm":
        print(json.dumps(operations.record_conflict_decision(store, record, origin="operator"), ensure_ascii=False))
    else:
        print("Decision not recorded.")


def menu(store):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        for family in catalogue.help_result()["families"]:
            print(f'{family["example"]}  {family["description"]}')
        return 0
    try:
        import readline
    except ImportError:
        pass
    else:
        readline.parse_and_bind("set enable-bracketed-paste on")
    while True:
        state = store.snapshot()
        status = system_status(store, state)
        print(f'Engineering Skills project {status["project"]}, scope {status["scope"]}')
        conflicts = {key: item for key, item in state.get("conflict_events", {}).items()
                     if item.get("session") == store.session}
        if conflicts:
            print("Receipt conflicts (acknowledgment clears only this reminder):")
            for item in conflicts.values():
                decisions = [event for event in state["decision_events"].values()
                             if event["record"].get("conflict_id") == item["id"]]
                acknowledged = any(event["record"].get("action") == "acknowledge" for event in decisions)
                if acknowledged:
                    continue
                print(json.dumps(dict(id=item["id"], request_id=item.get("request_id"),
                                      operation=item.get("operation"), field=item.get("field"),
                                      alternatives=item.get("alternatives", []),
                                      decision=decisions[-1]["record"] if decisions else None,
                                      acknowledged=acknowledged,
                                      status_command=f'eng_sk status {item.get("request_id")} --detail task',
                                      correction="Copy the conflict ID and comparison fingerprint from task detail; submit a select, correct, limit, require_decision, withdraw, or acknowledge JSON record to `eng_sk decide`."), ensure_ascii=False))
            print("Acknowledgment clears only the menu reminder. It does not resolve a conflict or change a selected outcome.")
        goals = [row for row in state.get("decision_goals", {}).values()
                 if row.get("status") == "ACTIVE" and row.get("session") == store.session]
        if goals:
            print("Active delegated goals:")
            for goal in goals:
                print(json.dumps({key: goal.get(key) for key in
                                  ("goal_id", "preference", "targets", "completion_checks",
                                   "permitted_operations", "exceptions", "revision")}, ensure_ascii=False))
        rules = [row for revisions in state.get("decision_rules", {}).values() for row in revisions]
        if rules:
            print("Project decision rules (active and historical):")
            for row in rules:
                print(json.dumps(dict(revision=row.get("revision"), active=row.get("active"),
                                      rule=row.get("rule"), event_id=row.get("event_id")), ensure_ascii=False))
            print("Change a rule with an owner `rule_approve` or `rule_withdraw` JSON record through `eng_sk decide`; each approval needs a higher revision.")
        for name, family in catalogue.FAMILIES.items():
            print(f'{family["slash"]}  {menu_state(name, status)}')
            print("  " + "  ".join(catalogue.terminal_examples(name, session=store.session)))
        try:
            line = input("Paste one command, or enter exit: ")
        except EOFError:
            return 0
        if line == "exit":
            return 0
        try:
            if line == "conflicts":
                conflict_menu_action(store, state)
                continue
            require(not re.search(r"[;&|`$<>\\]", line), "paste a command without shell syntax")
            if line.startswith("rollback "):
                from installers.native import component_controls as host

                approval = line.removeprefix("rollback ")
                confirm_host(host.rollback_preview(store, approval), lambda key: host.rollback(store, key))
                continue
            command = catalogue.parse(line)
            if command.host:
                from installers.native import component_controls as host

                confirm_host(host.preview(store, command), lambda key: host.apply(store, command, key), command)
                continue
            if command.handler == "plan":
                print(catalogue.FAMILIES["plan"]["recovery"])
                continue
            if command.accepts_record:
                print("Supply the registration record through the terminal control command with --record.")
                continue
            if command.effect == "write":
                revision = components.preview_revision(store, state, command)
                scope = status["scope"] if "session" in catalogue.FAMILIES[command.family]["scopes"] else "project"
                print(f'Preview for {status["project"]}, {scope} scope: {line}')
                key = (components.preference_key(command) if command.handler == "component"
                       else "location" if command.action in {"host", "local", "any"} else command.family)
                sessions = (components.affected_sessions(store, state, command.family, key)
                            if command.handler in {"policy", "component"} else [])
                if sessions:
                    print("Session overrides to clear: " + ", ".join(sessions))
                if command.handler == "component":
                    before = components.describe(store, state, command.family, key)
                    if before["status"] == "BLOCKED":
                        print(json.dumps(before, ensure_ascii=False))
                        continue
                    no_write = before["entries"][0]["access"] == "HOST_ONLY"
                    if no_write:
                        print(before["entries"][0]["recovery"])
                        continue
                    print(json.dumps(before, ensure_ascii=False))
                proposed_state = deepcopy(state)
                proposed = (components.change(store, proposed_state, command) if command.handler == "component"
                            else apply_command(store, proposed_state, command, None))
                print(json.dumps(handoff_receipt(command, scope, proposed, outcome="PREVIEW"), ensure_ascii=False))
                confirmation = "apply " + secrets.token_hex(4)
                if input(f"Type {confirmation} to confirm: ") != confirmation:
                    print(json.dumps(handoff_receipt(command, scope, proposed, outcome="CANCELLED"), ensure_ascii=False))
                    continue
                value = handoff_receipt(command, scope, control(store, line, preview_revision=revision))
            else:
                value = control(store, line)
            print(json.dumps(value, ensure_ascii=False))
        except EOFError:
            return 0
        except (ValueError, KeyError, TypeError, OSError) as exc:
            print(str(exc))


def read():
    value = json.load(sys.stdin)
    require(type(value) is dict, "supply one JSON object")
    return value


def read_exact():
    """Read one JSON object and refuse a duplicate field and a number that JSON does not permit."""
    from .session_start import invalid_constant

    try:
        value = json.loads(sys.stdin.read(), object_pairs_hook=unique_object, parse_constant=invalid_constant)
    except RecursionError:
        raise ValueError("the object holds a depth that the command cannot read") from None
    require(type(value) is dict, "supply one JSON object")
    return value


def require_planning(store, state):
    require(policy.resolve(store, state)["harness"], "harness off")
    components.require_skills(
        store, state, components.ROUTER, "engineering-discussion", components.KNOWLEDGE_SEARCH,
        "engineering-writing", "engineering-controlled-language",
    )


def plan_request(store, value):
    from .planning import case_request, plan

    state = store.snapshot()
    require_planning(store, state)
    if type(value) is dict and "question" in value:
        from .decisions import answer

        require(set(value) == {"question"}, "a question request holds only the field question")
        return answer(value["question"])
    return plan(case_request(store.project, value), store=store, state=state)


def render_report(store, payload):
    from .reporting import read_settings, report

    if "report_request" in payload:
        readback = payload.get("readback")
        report_request = payload.get("report_request")
        require(type(readback) is dict and readback.get("status") == "completed",
                "report delivery requires a completed readback")
        operation_id = text(readback.get("operation_id"), strict=True)
        require("operation_id" not in payload or payload["operation_id"] == operation_id,
                "report delivery readback operation ID differs")
        require(type(report_request) is dict and report_request.get("request_id") == operation_id,
                "report request operation ID differs")
        require(type(payload.get("remaining")) is list and not payload["remaining"],
                "report delivery has remaining targets")
        require(not payload.get("blocker"), "report delivery has a blocker")
        if "expected_effect" in payload:
            check = operations.check_effect(payload["expected_effect"], readback.get("observed_effect"))
            if check["status"] != "VERIFIED":
                raise ValueError(f"report delivery failed at {check['field']}: {check['reason']}")
        payload = report_request
    return report(payload, settings=read_settings(store), store=store)


def hook_reply(result):
    return dict(decision="block", reason=json.dumps(result, ensure_ascii=False))


def prompt_hook(store, event):
    from .planning import prompt_argument

    require(event["hook_event_name"] == "UserPromptSubmit", "expected direct prompt hook")
    prompt = event["prompt"]
    require(isinstance(prompt, str), "expected prompt text")
    if catalogue.recognized_family(prompt) == "plan":
        state = store.snapshot()
        active = components.effective(store, state, "hook", components.HOOK)
        if not active:
            return hook_reply(dict(status="BLOCKED", reason="prompt hook is controls-only"))
        try:
            argument = prompt_argument(prompt)
            if isinstance(argument, str) and not argument.endswith(".json"):
                require_planning(store, state)
                return dict(
                    hookSpecificOutput=dict(
                        hookEventName="UserPromptSubmit",
                        additionalContext=(
                            "Use Engineering Discussion to prepare a version 1 planning case. "
                            "Identify the decision, purpose, current revision, intended result and stop condition. "
                            "Retrieve applicable project procedures and evidence before asking for a missing input. "
                            "If the decision remains unclear, ask which decision the result must support. "
                            "Run eng_sk plan with the case once those fields are available."
                        ),
                    )
                )
            result = plan_request(store, argument)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            result = dict(status="BLOCKED", reason=str(exc))
        return dict(decision="block", reason=json.dumps(result, ensure_ascii=False))
    try:
        command = catalogue.parse(prompt)
    except ValueError:
        if prompt.startswith("/eng_sk_") or catalogue.malformed_natural_family(prompt):
            return dict(decision="block", reason=f"unknown control or invalid arguments. {catalogue.recovery(prompt)}")
        try:
            context = event.get("task_context")
            selected = operations.classify_prompt(prompt, context)
            similar = catalogue.similar_control(prompt)
            if selected is None or similar:
                reply = operations.prompt_route(store, prompt, context, _selection=selected)
                return operations.add_context(store, reply, similar) if similar else reply
            state = store.snapshot()
            if not components.effective(store, state, "hook", components.HOOK):
                return {}
            return operations.prompt_route(store, prompt, context, state=state, _selection=selected)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            return hook_reply(dict(status="BLOCKED", reason=str(exc)))
    if command.host or command.effect == "write":
        result = dict(status="PREVIEW", family=command.family, action=command.action,
                      recovery="Use eng_sk menu in the trusted local terminal." if command.host
                      else "Run the command in the trusted local terminal.")
        if command.family == "hook":
            result["component"] = components.preference_key(command)
        return hook_reply(result)
    if command.handler == "policy":
        state = store.snapshot()
        effective = policy.resolve(store, state)
        return hook_reply(dict(policy={command.family: effective[command.family]}))
    if command.handler in {"registry", "routing", "usage"}:
        return hook_reply(dict(status="BLOCKED", reason="Use the local terminal to read this control."))
    return hook_reply(control(store, prompt))


def invoke(store, args):
    action = args.action
    if action in ("decide", "stage-check", "stage-result"):
        if action == "decide":
            record = read()
            if isinstance(record, dict) and "action" in record:
                try:
                    with open("/dev/tty", "r", encoding="utf-8") as terminal_in, \
                            open("/dev/tty", "w", encoding="utf-8") as terminal_out:
                        confirmation = "confirm " + secrets.token_hex(4)
                        print(json.dumps({"action": record.get("action"), "event_id": record.get("event_id"),
                                          "conflict_id": record.get("conflict_id"),
                                          "goal_id": (record.get("goal") or {}).get("goal_id")
                                          if isinstance(record.get("goal"), dict) else None}), file=terminal_out)
                        if record.get("action") == "select_option":
                            from .decisions import choice_preview

                            print("\n".join(choice_preview(record)), file=terminal_out)
                        print(f"Type {confirmation} to record this local owner decision: ", end="", file=terminal_out, flush=True)
                        require(terminal_in.readline().strip() == confirmation, "owner decision confirmation failed")
                except OSError as error:
                    raise ValueError("owner decision requires an interactive local terminal") from error
                return operations.record_conflict_decision(store, record, origin="operator")
            return operations.decide(store, record)
        return {
            "stage-check": operations.stage_check,
            "stage-result": operations.stage_result,
        }[action](store, read())
    if action == "control":
        return control(store, args.command, read() if args.record else None)
    if action == "plan":
        return plan_request(store, read() if args.case is None else args.case)
    if action == "hook":
        event = read()
        from . import incidents

        captured = incidents.capture_hook(store, event, prompt_hook, operations.hook_size)
        return captured if captured is not None else prompt_hook(store, event)
    if action == "evaluate":
        pin = dict(id=args.resource, kb=args.kb, rev=args.revision,
                   snapshot=args.snapshot, scope=args.scope)
        edition, locator = getattr(args, "edition", None), getattr(args, "locator", None)
        if edition is not None or locator is not None:
            require(edition is not None and locator is not None, "supply both --edition and --locator")
            pin.update(edition=edition, locator=locator)
        return operations.evaluate_resource(store, pin, read())
    if action == "report":
        return render_report(store, read())
    if action == "route":
        return operations.route(args.role, args.mode, store=store, detail=getattr(args, "detail", "full"))
    if action == "confirm-vpn":
        with store.transaction() as state:
            policy.confirm(store, state, args.scope)
            return dict(confirmed_scope=args.scope)
    if action == "budget":
        budget = read()
        require(
            all(type(amount) is int and amount >= 0 for amount in budget.values()),
            "invalid budget",
        )
        with store.transaction() as state:
            state["budget"] = budget
            state["generation"] += 1
            return dict(budget=budget)
    if action == "dispatch":
        return dispatch.dispatch(store, read(), args.resume)
    if action == "reconcile":
        return dispatch.reconcile(store, read())
    if action == "stage":
        return registry.stage(store, read())
    if action == "stage-cad":
        from .procedure import stage_cad

        return stage_cad(store, args.operation, args.manifest)
    if action in ("activate", "rollback"):
        inactive = getattr(args, "to_inactive", False)
        require(
            not inactive or args.revision is None, "choose a revision or --to-inactive"
        )
        require(inactive or args.revision is not None, "supply the procedure revision")
        return registry.activate(
            store,
            args.operation,
            args.revision,
            args.previous,
            args.reviewer,
            rollback=action == "rollback",
            to_inactive=inactive,
        )
    if action == "inspect":
        from .capabilities import inventory

        state = store.snapshot()
        return dict(
            policy=policy.resolve(store, state),
            active=state["active"],
            history=state["history"],
            jobs={key: row["status"] for key, row in state["jobs"].items()},
            capabilities=inventory(store, state),
        )
    if action in ("prepare", "execute"):
        data = read()
        job = operations.prepare(store, args.operation, data)
        if action == "execute":
            if job.get("request_id") and job.get("status") in {
                    "PENDING", "BLOCKED", "VERIFIED", "FAILED", "INTERRUPTED", "CONFLICT", "QUARANTINED", "CLAIMED", "HANDED_OFF"}:
                return operations.continue_goal(store, job["request_id"], prepared_reply=job)
            if job["status"] == "AVAILABLE":
                handlers = {
                    "eng_sk control /eng_sk_status": "/eng_sk_status",
                    "eng_sk control /eng_sk_skills list": "/eng_sk_skills list",
                }
                entry_point = job.get("capability", {}).get("entry_point")
                if entry_point in handlers:
                    return control(store, handlers[entry_point])
                data = data.get("input", {}) if type(data) is dict else {}
                capability_id = job.get("capability", {}).get("id")
                entry_point = job.get("capability", {}).get("entry_point")
                access = job.get("capability", {}).get("access")
                if (capability_id == "catalog-dependency-expansion" and
                        entry_point == "catalog impact" and access == "read-only"):
                    required = {"kb", "kind", "id", "revision"}
                    if type(data) is dict and required <= data.keys():
                        from mcp_catalog import coordinator
                        from resources import query

                        args = dict(kb=data["kb"], kind=data["kind"], id=data["id"],
                                    rev=data["revision"])
                        if "snapshot" in data:
                            args["snapshot"] = data["snapshot"]
                        with coordinator(None, query, project=store.project,
                                         session_id=store.session) as (call, _):
                            return dict(status="AVAILABLE", capability=job["capability"],
                                        result=call(None, "impact", args))
                if (capability_id == "pinned-compatibility" and
                        entry_point == "eng_sk evaluate" and access == "read-only"):
                    required = {"kb", "id", "revision", "snapshot", "scope", "facts"}
                    if type(data) is dict and required <= data.keys():
                        pin = dict(kb=data["kb"], id=data["id"], rev=data["revision"],
                                   snapshot=data["snapshot"], scope=data["scope"])
                        return operations.evaluate_resource(store, pin, {"facts": data["facts"]})
                if (capability_id, entry_point) == ("planning", "eng_sk plan"):
                    return plan_request(store, data)
                if (capability_id, entry_point) == ("report-rendering", "eng_sk report"):
                    return render_report(store, data)
                if (capability_id, entry_point) == ("planned-operation", "eng_sk prepare"):
                    return operations.prepare(store, data["operation"], data["request"])
        return job
    if action == "record":
        return operations.record_work(store, read_exact())
    if action == "delegate":
        from .delegation import check_delegation, delegate

        return (check_delegation if args.check else delegate)(store, read())
    if action == "recall":
        return operations.recall_page(store, store.snapshot(), sys.stdin.read() if args.text == "-" else args.text,
                                      operation=args.operation, task=args.task, after=args.after,
                                      sources=args.source, limit=args.limit)
    if action == "resume":
        return operations.continue_goal(store, args.request_id, resume=True)
    if action == "status":
        require(not (args.since or args.reference) or args.detail == "task", "use --detail task")
        return operations.job_action(store, action, args.request_id, detail=args.detail,
                                     since=args.since, reference=args.reference)
    if action == "recover":
        return operations.job_action(store, action, args.request_id, force=getattr(args, "force", False))
    return operations.job_action(store, action, args.request_id)


def slash_arguments(argv):
    """Read the form `eng_sk /eng_sk_status` from each start point, as the installed program does."""
    start = 2 if argv[:1] == ["--session"] else 0
    head, rest = argv[:start], argv[start:]
    if not rest or not rest[0].startswith("/eng_sk_"):
        return argv
    return [*head, "plan", *rest[1:]] if rest[0] == "/eng_sk_plan" else [*head, "control", " ".join(rest)]


def exit_code(action, value):
    """Return 1 for a request without a usable result, and for a status of such a request."""
    status = value.get("status")
    if action == "delegate":
        return int("READY" != status and value.get("result") != "PASS")
    if action == "recover" and status == "INTERRUPTED":
        return 0  # The command reached its goal.
    return int(operations.lacks_result(value) or value.get("claim_state") == "ENDED"
               or (status == "HANDED_OFF" or value.get("open_effects")) and action in {"execute", "resume"}
               or status == "CANCELLED" and action in {"execute", "resume", "dispatch"})


def main(argv=None):
    argv = slash_arguments(sys.argv[1:] if argv is None else list(argv))
    if argv[:1] == ["benchmark"]:
        from .benchmark.commands import main as benchmark

        return benchmark(argv[1:])
    if argv[:1] == ["kb-stats"]:
        from .benchmark.kb import main as kb_stats

        return kb_stats(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("menu", help="view engineering controls and preview a local change")
    usage_cmd = commands.add_parser("workflow-usage", help="read aggregate workflow incident and dispatch evidence")
    usage_filter = usage_cmd.add_mutually_exclusive_group()
    usage_filter.add_argument("--request-id")
    usage_filter.add_argument("--goal-id")
    commands.add_parser("benchmark", help="run, compare and verify the benchmark: eng_sk benchmark --help")
    commands.add_parser("kb-stats", help="read-only statistics of the knowledge bases: eng_sk kb-stats --help")
    cmd = commands.add_parser("control")
    cmd.add_argument("command")
    cmd.add_argument(
        "--record", action="store_true", help="read a catalogue registration on stdin"
    )
    for action in (
        "hook",
        "budget",
        "reconcile",
        "inspect",
        "stage",
        "mcp",
        "decide",
        "stage-check",
        "stage-result",
    ):
        commands.add_parser(action)
    cmd = commands.add_parser("report", help="check and render supplied evidence and named project records on stdin")
    cmd.add_argument("--view", choices=("json", "markdown"), default="json")
    commands.add_parser(
        "plan", help="compare decision routes from JSON on stdin"
    ).add_argument("case", nargs="?", help="project-relative JSON case")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("resource")
    evaluate.add_argument("--kb", default="engineering")
    evaluate.add_argument("--revision", type=int, required=True)
    evaluate.add_argument("--snapshot", required=True)
    evaluate.add_argument("--scope", required=True)
    evaluate.add_argument("--edition")
    evaluate.add_argument("--locator")
    route = commands.add_parser("route")
    route.add_argument("role")
    route.add_argument(
        "--mode", choices=("wait", "discussion", "local-retrieval"), default="wait"
    )
    route.add_argument("--detail", choices=("full", "compact"), default="full")
    cad = commands.add_parser("stage-cad")
    cad.add_argument("operation")
    cad.add_argument("--manifest", required=True)
    commands.add_parser("confirm-vpn").add_argument("scope")
    commands.add_parser("dispatch").add_argument("--resume", action="store_true")
    for action in ("activate", "rollback"):
        cmd = commands.add_parser(action)
        cmd.add_argument("operation")
        if action == "rollback":
            cmd.add_argument("revision", nargs="?")
            cmd.add_argument("--to-inactive", action="store_true")
        else:
            cmd.add_argument("revision")
        cmd.add_argument("--reviewer", required=True)
        cmd.add_argument("--previous", required=action == "rollback")
    for action in ("prepare", "execute"):
        commands.add_parser(action).add_argument("operation")
    status = commands.add_parser("status")
    status.add_argument("request_id")
    status.add_argument("--detail", choices=("task", "decisions", "record"))
    view = status.add_mutually_exclusive_group()
    view.add_argument("--since")
    view.add_argument("--reference", nargs=4, metavar=("KIND", "ID", "REVISION", "DIGEST"))
    recall = commands.add_parser("recall", help="find earlier work on the object that a request names, with its context")
    recall.add_argument("text", nargs="?", help="request text, or - for standard input. Without it, the reply gives each task")
    recall.add_argument("--source", action="append", default=[], choices=(*operations.RECALL_SOURCES, "all"),
                        help="source to search; repeat the option for several. The default is tasks. documents holds the Markdown files, "
                             "helpers the functions of the Python files")
    recall.add_argument("--operation", help="operation of the request, for the owner rules")
    recall.add_argument("--task", help="request ID of the current task")
    recall.add_argument("--limit", type=reference_count,
                        help=f"number of references of one page, or all. The default is {operations.PASSAGE_PAGE} for the documents, "
                             f"{operations.PASSAGE_PAGE} for the helpers and {operations.RECALL_PAGE} for the other sources")
    recall.add_argument("--after", help="cursor of the previous page")
    commands.add_parser("record", help="record work that an agent did outside the launcher from JSON on stdin; the record is REPORTED "
                                       "and gives no authority")
    delegate = commands.add_parser("delegate", help="prepare a part of a request for another agent from JSON on stdin")
    delegate.add_argument("--check", action="store_true",
                          help="compare the return of the agent with its receipt from JSON on stdin")
    for action in ("resume", "recover", "cancel"):
        cmd = commands.add_parser(action)
        cmd.add_argument("request_id")
        if action == "recover":
            cmd.add_argument("--force", action="store_true", help="end the claim of a process that still runs")
    args = parser.parse_args(argv)
    try:
        store = Store(session=args.session)
        if args.action == "menu":
            return menu(store)
        if args.action == "workflow-usage":
            state = store.snapshot()
            require(policy.resolve(store, state)["harness"], "harness off")
            from . import workflow_usage

            value = workflow_usage.report(store, state, request_id=args.request_id, goal_id=args.goal_id)
        elif args.action == "mcp":
            action_mcp.serve(store)
            return 0
        else:
            value = invoke(store, args)
        value = operations.expose_conflict_notice(value)
        if args.action == "report" and args.view == "markdown":
            from .reporting import emit_markdown

            return emit_markdown(value, sys.stdout, sys.stderr)
        notice = value.get("conflict_notice") if isinstance(value, dict) else None
        if notice:
            print(notice, file=sys.stderr, flush=True)
        if isinstance(value, dict):
            for child in value.get("conflict_notices", []):
                print(child.get("notice", "Conflict " + str(child.get("id", "unknown"))), file=sys.stderr, flush=True)
        print(json.dumps(value, ensure_ascii=False, allow_nan=False))
        if args.action == "evaluate":
            return 0 if value["applicable"] else 1
        return exit_code(args.action, value)
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        ImportError,
        subprocess.SubprocessError,
    ) as exc:
        diagnostic = operations.safe_failure(
            exc,
            operation=getattr(args, "operation", None) if args.action in {"prepare", "execute"} else None,
            request_id=getattr(args, "request_id", None),
            source="stdin" if args.action in {"prepare", "execute"} else None,
        )
        print(json.dumps(diagnostic), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

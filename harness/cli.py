"""Operator entry point for the engineering harness."""

import argparse
from .boundary import Boundary, read_input
from contextlib import ExitStack
from contextvars import ContextVar
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from . import (action_mcp, commands as catalogue, components, dispatch, dreamon, interface, local_models, operations, policy,
               providers)
from kb.database import storage_warning
from .checks import record_stop
from .state import Store, digest, in_hook, project_binding, require, session_option, text, unique_object


_PROMPT_REFRESH_STOP = ContextVar("prompt_refresh_stop", default=None)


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
        effective={key: effective[key] for key in (*settings, "locations", "vpn_confirmed")},
        restrictions=[
            {"rule": item["rule"],
             "source": "system policy" if item["source"] == "/etc/engineering-skills/policy.json"
             else "project policy" if Path(item["source"]).name == "policy.json"
             else "project or ancestor instructions",
             "path": source_path(store, item["source"]),
             **{key: item[key] for key in ("state", "condition", "applies", "text", "overridden") if key in item}}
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
        **({"warning": warning} if (warning := storage_warning(store.project)) else {}),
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
    if command.handler == "dreamon":
        # A preview: control() does the work, because one iteration can need hours.
        return dict(area=key, areas=dreamon.settings(state))
    raise ValueError("missing command handler")


DREAMON_AGENT = "engineering-skills:dreamon-helper"


def helper_limit(command):
    """The number of helpers that work at one time in one run."""
    from .dreamon_run import HELPERS

    args = command.dreamon_args
    return int(args[args.index("--helpers") + 1]) if "--helpers" in args else HELPERS


def dreamon_prompt_run(store, command):
    """Start a typed DreamOn run as its own process. Return its ID and its commands at once."""
    from contextlib import closing
    from . import dreamon_assistance, dreamon_run

    # A bound project has its own entry. The program `eng_sk` is absent from the shell of many clients.
    binding = project_binding(store.project)
    entry = (["uv", "run", "python", "-B", str(binding.with_name("run.py")), "scripts/eng_sk.py"]
             if binding and not shutil.which("eng_sk") else ["eng_sk"])
    program = shlex.join([*entry, *session_option(store.session)])
    reader, stop = f"{program} {catalogue.DREAMON_SLASH} status", f"{program} {catalogue.DREAMON_SLASH} stop"
    selected, _ = catalogue.repair_selectors(command.dreamon_args[1:])
    try:
        ident, new = (dreamon.running(store) or {}).get("run"), False
        if not ident:
            ident, new = dreamon_run.start(store, command.dreamon_args)
        state = store.snapshot()
        if selected:
            reader += f" --pass {ident}"
            scoped = dreamon_run.command(store, ("status", "--pass", ident))
            named, groups = scoped["helper_assignments"], scoped["helper_groups"]
        else:
            with closing(dreamon_run.database(store, False)) as db:
                named = dreamon_run.own_assignments(store, db, state)
                groups = dreamon_run.by_group(store, db, named)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        return hook_reply(dict(status="BLOCKED", reason=str(exc)))
    first = (f"The DreamOn run {ident} works already. This prompt started no second run." if not new else
             f"The DreamOn run {ident} started as its own process.")
    first += " It ends when no eligible finding is left, when the user stops it or at a limit of the caller."
    limit = helper_limit(command)
    if not limit or all(value["mode"] == "off" for area in catalogue.AREAS
                        for value in dreamon_assistance.settings(state, area).values()):
        return hook_reply(dict(status="RUNNING", run=ident, text=first, status_command=reader, stop_command=stop))
    resume = (f"{catalogue.DREAMON_SLASH} run --resume {ident}" if selected
              else shlex.join([catalogue.DREAMON_SLASH, *command.dreamon_args]))
    lines = [first, f"Tell the user the run ID, the status command `{reader}` and the stop command `{stop}`.",
             "The run saves helper assignments while it works. The field `helper_assignments` of the status names the "
             f"assignments of this session. This run permits {limit} helpers at one time. It takes each answer and saves the "
             "next assignment. Read the status again after each answer.",
             "Do the complete process. The field `helper_groups` of the status names the assignments of each group "
             "and its reason: the same message, function, file or report. For each group, "
             f"start one `{DREAMON_AGENT}` agent. "
             "Use a subagent when the client has no such agent. When you can start no subagent, do this work yourself. "
             "Give it the IDs of its group and the two commands. It takes one assignment after the other. Each assignment gets its "
             "own answer and its own test. Give a free agent the next assignments of its group or the next group. After a "
             "correction with many turns, start a new agent.",
             "The start of this run permits its helpers, corrections, tests and local commits in this project. A helper writes "
             "a correction only as the patch file that the packet names. DreamOn tests it and commits it.",
             f"Read one packet: `{program} {catalogue.DREAMON_SLASH} review --assignment ID`.",
             f"Return its typed answer: `{program} record` with the `dreamon_advice` JSON envelope on standard input.",
             *([] if selected else ["When the field `levels` of the status counts bugs `without` a level, start one more helper before the others. It "
             f"reads `{program} {catalogue.DREAMON_SLASH} level` and returns the levels with `{program} record` and the "
             "`dreamon_levels` JSON envelope on standard input. The run takes the highest level first."]),
             f"When an answer comes after the end of the run, resume: `{program} {resume}`."]
    if named:
        lines.append("Assignment IDs without an answer now: " + "; ".join(map(" ".join, groups.values()))
                     + ". A semicolon stands between two groups.")
    return operations.hook_context("\n".join(lines))


def terminal_helpers(store, command, value):
    """A terminal starts no helper. Say so and keep the saved assignments."""
    if command.action != "run" or not isinstance(value, dict):
        return value
    selected, _ = catalogue.repair_selectors(command.dreamon_args[1:])
    count = value.get("helpers_waiting", 0) if selected else len(catalogue.waiting_helpers(store))
    if not count:
        return value
    resume = value.get("resume_command") if selected else f"{catalogue.DREAMON_SLASH} run"
    return dict(value, helpers=f"Helpers are unavailable in this terminal. {count} assignments stay saved. "
                               f"Type `{resume}` in an interactive client to start the helpers.")


def dreamon_command(store, command, *, manual=False, deliver=None, host=None, stop=None, helpers=True):
    """Dispatch project DreamOn controls without changing the legacy area controls. Without `helpers` the caller can
    start none, so the run binds no assignment to its session."""
    from . import dreamon_run

    words = list(command.dreamon_args)
    terminal_limit = command.action == "run" and not helpers and "--helpers" not in words
    if terminal_limit:
        words[1:1] = ["--helpers", "0"]
    options = {} if stop is None else dict(stop=stop)
    if terminal_limit:
        options["terminal_limit"] = True
    if host is not None and command.action in ("run", "propose", "implement", "fix") and not dreamon_loop(command):
        options["host"] = host
    if ((command.action in ("authorize", "memory-decision") or automatic_full_command(command))
            and sys.stdin.isatty() and sys.stderr.isatty()):
        def review(grant):
            print(json.dumps(grant, indent=2, ensure_ascii=False), file=sys.stderr)
            return confirm_dreamon(command, file=sys.stderr)
        options["confirm"] = review
    return dreamon_run.command(store, words, manual=manual, deliver=deliver, **options)


def automatic_full_command(command):
    """True for a change of automatic full mode. The run module asks the owner to confirm it."""
    return command.dreamon_args[1:] == (catalogue.AUTOMATIC_FULL,)


def dreamon_loop(command):
    return command.action == "run" and any(word in {"--iterations", "--until-idle"} for word in command.dreamon_args)


def confirm_dreamon(command, *, file):
    """Ask the current operator to confirm the displayed command at the local terminal."""
    confirmation = "apply " + secrets.token_hex(4)
    args = list(command.dreamon_args)
    if len(args) == 2 and args[0] in ("on", "off", "run") and args[1] in catalogue.AREAS:
        args.insert(1, "--area")
    print("DreamOn command: " + shlex.join([catalogue.DREAMON_SLASH, *args]), file=file)
    print(f"Type {confirmation} to confirm: ", end="", file=file, flush=True)
    try:
        return input() == confirmation
    except EOFError:
        return False


def deliver_dreamon_iteration(report):
    print(json.dumps({"dreamon_iteration": report}, ensure_ascii=False, allow_nan=False),
          file=sys.stderr, flush=True)


def control(store, command, record=None, *, preview_revision=None):
    command = catalogue.parse(command)
    require(record is None or command.accepts_record, "this command accepts no registration record")
    if command.dreamon_args is not None:
        return dreamon_command(store, command)
    if command.host:
        from installers.native.component_controls import preview

        return preview(store, command)
    if command.handler == "help":
        return catalogue.help_result(command.argument)
    if command.handler == "knowledge":
        from . import acquisition
        return acquisition.run(store, command.action, record)
    if command.handler == "memory":
        from . import memory_report
        return memory_report.read(store, detail=command.action == "report")
    if command.handler == "system_status":
        return system_status(store, store.snapshot())
    if command.handler == "component" and command.effect == "read":
        key = None if command.action == "list" else components.preference_key(command)
        result = components.describe(store, store.snapshot(), command.family, key)
        if command.family == "hook" and result["entries"]:
            from installers.native.component_controls import observed_claude_hooks, observed_hook, observed_session_hook

            result["entries"][0]["claude_code"] = observed_claude_hooks(
                store, "SessionStart" if key == components.SESSION_HOOK else "UserPromptSubmit")

            if key == components.SESSION_HOOK:
                result["entries"][0].update(observed_session_hook(store))
            else:
                result["entries"][0]["registration"] = observed_hook(store)
        return result
    if command.handler == "plan":
        return plan_request(store, command.argument)
    if command.handler == "local_model":
        return local_models.control(command.family, command.action, command.argument)
    if command.handler == "dreamon":
        return dreamon.control(store, command.action, command.argument, record)
    if command.effect == "read" or (command.accepts_record and record is None):
        return apply_command(store, store.snapshot(), command, record)
    with store.transaction() as state:
        if preview_revision is not None:
            require(components.preview_revision(store, state, command) == preview_revision, "command preview expired")
        if command.handler == "component":
            return components.change(store, state, command)
        return apply_command(store, state, command, record)


def menu_state(name, status, state):
    if name == "dreamon":
        from .dreamon_run import options

        stages = ", ".join(a for a in catalogue.AREAS if options(state, a)["enabled"]) or "off"
        legacy = ", ".join(a for a, row in dreamon.settings(state).items() if row["on"]) or "off"
        from .dreamon_assistance import settings
        methods = [a + " " + ", ".join(k + "=" + v["mode"] for k, v in settings(state, a).items())
                   for a in catalogue.AREAS]
        return f"stage settings {stages}, legacy areas {legacy}, agent assistance " + " / ".join(methods)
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
    elif command.handler == "dreamon":
        requested = action if command.argument is None else f"{action} {command.argument}"
        if command.argument and action != "run":
            requested, row = action in ("on", "auto_on"), value["areas"][command.argument]
            effective = row["auto" if action.startswith("auto") else "on"]
    elif command.handler == "registry":
        requested, effective = ("remove", "removed") if action == "remove" else (action == "enable",) * 2
    elif family == "refresh":
        requested = "refresh availability"
        effective = "refreshed"
    if outcome in {"CANCELLED", "PREVIEW"}:
        effective = "UNKNOWN" if outcome == "CANCELLED" else effective
    session_hook = family == "hook" and command.argument == components.SESSION_HOOK
    selection = "hook session" if session_hook else family
    if family == "dreamon" and command.dreamon_args is None:
        selection = "dreamon export" if action == "stats" else "dreamon area"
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
            print(f'{family["slash"]}  {menu_state(name, status, state)}')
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
            if line.startswith("/eng_sk_dreamon confirm "):
                from .dreamon_assistance import confirm
                def confirm_assistance(request):
                    challenge = "apply " + secrets.token_hex(4)
                    print(json.dumps(request))
                    return input(f"Current agent, local references only, no additional charge. Type {challenge}: ") == challenge
                print(json.dumps(confirm(store, line.split(" ", 2)[2], confirm_assistance)))
                continue
            if line.startswith("rollback "):
                from installers.native import component_controls as host

                approval = line.removeprefix("rollback ")
                confirm_host(host.rollback_preview(store, approval), lambda key: host.rollback(store, key))
                continue
            # Accept the exact terminal spelling shown in the menu without invoking a shell.
            if line.split(maxsplit=2)[:2] in (["eng_sk", catalogue.DREAMON_SLASH], ["eng_sk", "/eng_sk_memory"], ["eng_sk", "/eng_sk_knowledge"]):
                line = line.removeprefix("eng_sk ")
            command = catalogue.parse(line)
            if command.dreamon_args is not None:
                if (command.effect == "write" and command.action not in ("authorize", "memory-decision")
                        and not automatic_full_command(command) and not confirm_dreamon(command, file=sys.stdout)):
                    print(json.dumps(dict(status="CANCELLED")))
                    continue
                manual = dreamon_loop(command)
                value = dreamon_command(store, command, manual=manual, helpers=False,
                                        deliver=deliver_dreamon_iteration if manual else None)
                print(json.dumps(terminal_helpers(store, command, value), ensure_ascii=False, allow_nan=False))
                continue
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
                value = control(store, line, preview_revision=revision)
                if not (command.handler == "dreamon" and command.action in {"run", "stats"}):
                    value = handoff_receipt(command, scope, value)
            else:
                value = control(store, line)
            print(json.dumps(value, ensure_ascii=False))
        except EOFError:
            return 0
        except (ValueError, KeyError, TypeError, OSError) as exc:
            print(str(exc))


def read():
    value = json.loads(read_input(sys.stdin))
    require(type(value) is dict, "supply one JSON object")
    return value


def read_exact(raw=None):
    """Read one JSON object and refuse a duplicate field and a number that JSON does not permit."""
    from .session_start import invalid_constant

    try:
        value = json.loads(read_input(sys.stdin) if raw is None else raw,
                           object_pairs_hook=unique_object, parse_constant=invalid_constant)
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
        from .experiments import for_question

        require(set(value) == {"question"} and type(value["question"]) is dict,
                "a question request holds only the field question")
        question = value["question"]
        return answer(question, protocols=for_question(store, state, question))
    if type(value) is dict and set(value) == {"investigation"}:
        from .investigations import prepare

        return prepare(value["investigation"], store=store)
    if type(value) is dict and set(value) == {"experiment"}:
        from .experiments import view

        return view(store, state, value["experiment"])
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
    gaps = []
    if "writer_response" in payload:
        payload = dict(payload)
        response = payload.pop("writer_response")
        supplied = payload.get("response_context")
        proposed = response.get("writing_context") if isinstance(response, dict) else None
        if not isinstance(proposed, dict):
            gaps.append("The hook response supplies no report writing context.")
        elif "response_context" in payload and not isinstance(supplied, dict):
            gaps.append("The direct response context prevents mapping the hook writing context.")
        else:
            mapped = dict(supplied or {})
            for key in ("purpose", "required_content", "writer_view", "communication_review", "unresolved", "template_gap"):
                if key not in proposed:
                    continue
                value = proposed[key]
                valid = (isinstance(value, list) and all(isinstance(item, str) for item in value)
                         if key in {"required_content", "unresolved"} else isinstance(value, str))
                if not valid:
                    gaps.append(f"The hook writing context has an invalid value for {key}.")
                elif key in mapped and mapped[key] != value:
                    gaps.append(f"The direct response context and the hook writing context differ for {key}.")
                else:
                    mapped[key] = value
            payload["response_context"] = mapped
    return report(payload, settings=read_settings(store), store=store, presentation_gaps=gaps)


def hook_reply(result):
    return dict(decision="block", reason=json.dumps(result, ensure_ascii=False))


VPN_STORED = {
    "on": "The launcher read this prompt and set the VPN check of the project to on.",
    "off": "The launcher read this prompt and set the VPN check of the project to off.",
    "confirmed": "The launcher read this prompt and recorded for the project that the VPN is connected.",
}


def vpn_prompt(store, prompt):
    """Store the VPN setting that a prompt of the live discussion gives, or name an order of a file that nobody settled.

    A sentence on the use of the VPN that sets nothing stands in the reply.

    Return the sentence for the reply and the function that records that the reply holds it. An unreadable journal gives none.
    Conversation without a VPN and without an order in a file reads no journal.
    """
    named_vpn = policy.VPN.search(prompt.casefold())
    try:
        if not named_vpn and not policy.vpn_orders(policy.resolve(store, store.empty())):
            return "", None
        state = store.snapshot()
        effective = policy.resolve(store, state)
        if not effective["harness"] or not components.effective(store, state, "hook", components.HOOK):
            return "", None
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return "", None
    found, unread = [], []
    if named_vpn:
        found, unread = policy.vpn_settings(operations.INACTIVE_TEXT.sub(lambda quoted: " " * len(quoted[0]), prompt))
    unread = ("The launcher set no VPN value from: " + "; ".join(f"`{operations.shortened(sentence.strip())}`" for sentence in unread) + ". "
              "The user sets it with `/eng_sk_vpn on`, `/eng_sk_vpn off` or `I am on the VPN`.") if unread else ""
    if found:
        try:
            with store.transaction() as state:
                for setting in found:
                    if setting == "confirmed":
                        policy.confirm(store, state, source="prompt")
                    elif state["preferences"].get("vpn") is not (setting == "on"):
                        policy.change(store, state, "vpn", setting)
                effective = policy.resolve(store, state)
        except (ValueError, OSError) as error:
            return f"The launcher could not save the VPN setting of this prompt: {error}.", None
        shown = " ".join(VPN_STORED[setting] for setting in dict.fromkeys(found))
        if "off" in found and effective["vpn"]:
            shown += " A policy file still sets require_vpn, so the check stays on."
        return " ".join(filter(None, (shown, unread))), None
    orders = policy.vpn_orders(effective)
    if effective["vpn_confirmed"] or not orders:
        return unread, None
    named = policy.digest(orders)
    if state.get("vpn", {}).get("named") == named:
        return unread, None
    sources = "; ".join(dict.fromkeys(
        source_path(store, row["source"]) + (f' ({row["condition"]})' if "condition" in row else "") for row in orders))
    mandatory = any(Path(row["source"]).name == "policy.json" for row in orders)

    def record():
        with store.transaction() as state:
            state.setdefault("vpn", {})["named"] = named

    sentence = (f'The VPN check is on, and no confirmation exists. Source: {operations.shortened(sources)}. '
                "The user settles it once for the project, with a sentence such as `I am on the VPN`, with `eng_sk confirm-vpn`"
                + (". " if mandatory else ", or with `/eng_sk_vpn off`. ") + "No background process asks about the VPN or waits for it.")
    return " ".join(filter(None, (unread, sentence))), record


# A block with one of these reasons comes from a package or a component that fails. It blocks the route, not the prompt.
ROUTE_FAILURES = {"compact-source-unverified", "compact-index-unavailable", "compact-byte-limit",
                  "required-component-unavailable"}


def unblocked(reply):
    """Give a blocked route of a failure as context. Every other block stays."""
    if reply.get("decision") != "block":
        return reply
    try:
        value = json.loads(reply["reason"])
        route = dict(value["route"])
        if route["reason"] not in ROUTE_FAILURES and "cause" not in route:
            return reply
    except (ValueError, KeyError, TypeError):
        return reply
    if value["reason"] != route["reason"]:
        route["cause"] = value["reason"]
    if "vpn" in value:
        route["vpn"] = value["vpn"]
    for key in ("message_access", "writer_instructions"):
        if key in value:
            route[key] = value[key]
    operations.refresh_route_digest(route)
    context = operations.hook_context("Routing decision: " + operations.encode(route).decode())
    if operations.hook_size(context) <= operations.delivery_limits()[0]:
        return context
    if instructions := route.get("writer_instructions"):
        return operations.hook_context("Writer instructions: " + operations.encode(instructions).decode())
    return operations.hook_context("Engineering Skills could not supply the route.")


_HOOK_EVENT_TOKEN = object()


def prompt_hook(store, event):
    """Answer one prompt of the live discussion. A VPN setting takes effect here, because the user gives it before a launch."""
    require(event["hook_event_name"] == "UserPromptSubmit", "expected direct prompt hook")
    event = {key: value for key, value in event.items() if key not in {
        "_internal_hook", "_model_result", "_model_checked", "_source_offsets", "_source_length",
        "_source_prefix_span"}}
    event["_internal_hook"] = _HOOK_EVENT_TOKEN
    prompt = event["prompt"]
    require(isinstance(prompt, str), "expected prompt text")
    # Text of another session or of a client notification gives no order, no setting and no goal of the user.
    from .incidents import user_text_with_offsets

    typed, source_offsets = user_text_with_offsets(prompt)
    event = dict(event, _source_offsets=source_offsets, _source_length=len(prompt))
    if typed != prompt:
        if not typed:
            return {}
        event, prompt = dict(event, prompt=typed), typed
    # A command skill of a Claude Code plugin reaches the hook as /engineering-skills:eng_sk_NAME.
    named = re.sub(r"\A/(?:engineering-skills:)?eng[-_]sk[-_]", "/eng_sk_", prompt)
    if named != prompt:
        # A command alias still identifies the original prefix as one source span.
        event["_source_prefix_span"] = (source_offsets[0], source_offsets[len(prompt) - len(named) + len("/eng_sk_") - 1] + 1)
        event, prompt = dict(event, prompt=named), named
    if any(event.get(flag) is True for flag in ("replay", "inspection", "simulation")):
        return unblocked(prompt_reply(store, event))
    if (prompt.startswith("/eng_sk_") or catalogue.recognized_family(prompt)
            or catalogue.malformed_natural_family(prompt) or catalogue.similar_control(prompt)):
        return prompt_reply(store, event)
    try:
        catalogue.parse(prompt)
        return prompt_reply(store, event)
    except ValueError:
        sentence, record = vpn_prompt(store, prompt)

    def answer():
        return operations.with_correction(store, prompt, lambda: prompt_reply(store, event))

    if not sentence:
        return unblocked(answer())
    with operations.hook_lead(sentence):
        reply = answer() or operations.hook_context("")
    if reply.get("decision") == "block":
        # The sentence can use the bytes that a route needs, and it blocks no request.
        plain = prompt_reply(store, event)
        if plain.get("decision") != "block":
            return plain
        reply = hook_reply(dict(json.loads(plain["reason"]), vpn=sentence))
        if operations.hook_size(reply) > operations.delivery_limits()[0]:
            return unblocked(plain)
    if record:
        try:
            record()
        except (ValueError, OSError):
            pass  # The next prompt names the order again.
    return unblocked(reply)


def prompt_reply(store, event):
    from .planning import prompt_argument

    if event.get("_internal_hook") is not _HOOK_EVENT_TOKEN:
        event = {key: value for key, value in event.items() if not key.startswith("_")}
    prompt = event["prompt"]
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
            if any(event.get(flag) is True for flag in ("replay", "inspection", "simulation")):
                return hook_reply(dict(status="PREVIEW", reason="synthetic prompt does not run the planning case"))
            result = plan_request(store, argument)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            result = dict(status="BLOCKED", reason=str(exc))
        return dict(decision="block", reason=json.dumps(result, ensure_ascii=False))
    try:
        command = catalogue.parse(prompt)
    except ValueError:
        if prompt.startswith("/eng_sk_") or catalogue.recognized_family(prompt) or catalogue.malformed_natural_family(prompt):
            return dict(decision="block", reason=f"unknown control or invalid arguments. {catalogue.recovery(prompt)}")
        selected = None
        try:
            context = event.get("task_context")
            selected = operations.classify_prompt(prompt, context)
            if selected and _PROMPT_REFRESH_STOP.get() is False and (
                    selected["intent"] == "stop" or any(map(operations.stop_request, selected["constraints"]))):
                _PROMPT_REFRESH_STOP.set(True)
            similar = catalogue.similar_control(prompt)
            if selected is None or similar:
                if not event.get("_model_checked"):
                    event["_model_result"] = operations.classify_request_model(prompt, context)
                    event["_model_checked"] = True
                reply = operations.prompt_route(store, prompt, context, _selection=selected,
                                                _source_offsets=event.get("_source_offsets"),
                                                _source_length=event.get("_source_length"), _model_result=event.get("_model_result"))
                return operations.add_context(store, reply, similar) if similar else reply
            state = store.snapshot()
            if not components.effective(store, state, "hook", components.HOOK):
                return {}
            selected = operations.apply_hook_goal_stops(store, selected, event)
            if selected.get("stopped_goals"):
                state = store.snapshot()
            # The owner turned routing off. The stop of a goal above still applies.
            if not components.effective(store, state, "skills", components.ROUTER):
                return {}
            if selected["intent"] != "stop" and not event.get("_model_checked"):
                event["_model_result"] = operations.classify_request_model(prompt, context)
                event["_model_checked"] = True
            return operations.prompt_route(store, prompt, context, state=state, _selection=selected,
                                           _source_offsets=event.get("_source_offsets"),
                                           _source_length=event.get("_source_length"),
                                           _model_result=event.get("_model_result"))
        except (ValueError, KeyError, TypeError, OSError, AttributeError):
            return operations.writer_fallback(
                store, prompt, "The hook could not supply the route.",
                source_offsets=event.get("_source_offsets"), source_length=event.get("_source_length"))
    if command.dreamon_args is not None:
        if dreamon_loop(command):
            return hook_reply(dict(status="BLOCKED", reason="Confirm a DreamOn loop in the trusted local terminal."))
        live = not any(event.get(flag) is True for flag in ("replay", "inspection", "simulation"))
        if live and command.action == "run":
            return dreamon_prompt_run(store, command)
        if live and command.action == "stop":
            try:
                return hook_reply(dreamon_command(store, command))
            except (ValueError, KeyError, TypeError, OSError) as exc:
                return hook_reply(dict(status="BLOCKED", reason=str(exc)))
        if command.action == "status":
            try:
                # The user reads the sentences of the status. The terminal shows each field.
                return dict(decision="block", reason=dreamon_command(store, command)["text"])
            except (ValueError, KeyError, TypeError, OSError) as exc:
                return hook_reply(dict(status="BLOCKED", reason=str(exc)))
        if command.effect == "read":
            return hook_reply(dict(status="BLOCKED", reason="Run this DreamOn reader in the local terminal."))
    if (command.family == "vpn" and command.effect == "write"
            and not any(event.get(flag) is True for flag in ("replay", "inspection", "simulation"))):
        # The user gives this command in the live discussion, so it takes effect without the terminal.
        return hook_reply(handoff_receipt(command, "project", control(store, prompt)))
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
    if command.handler == "dreamon" and command.action == "status":
        return hook_reply(dreamon.short_status(store))
    if command.handler in {"registry", "routing", "usage", "dreamon", "memory", "knowledge"}:
        return hook_reply(dict(status="BLOCKED", reason="Use the local terminal to read this control."))
    return hook_reply(control(store, prompt))


def confirm_owner(record):
    """Ask the owner at the terminal to confirm a decision."""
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
            elif str(record.get("action", "")).startswith("experiment_"):
                print(json.dumps({key: record[key] for key in ("protocol", "observation", "reason", "previous_digest")
                                  if key in record}, ensure_ascii=False), file=terminal_out)
            if record.get("action") in ("discussion_consent", "discussion_withdraw"):
                print(json.dumps({key: record[key] for key in ("discussion_id", "spec", "reason")
                                  if key in record}, ensure_ascii=False), file=terminal_out)
            if record.get("action") in ("handoff_issue", "handoff_withdraw"):
                if record["action"] == "handoff_issue":
                    receipt = record.get("receipt")
                    require(type(receipt) is dict and type(receipt.get("assignment")) is dict,
                            "owner issue needs an assignment receipt")
                    assignment = receipt["assignment"]
                    preview = {key: assignment.get(key) for key in ("request", "task", "inputs", "outputs", "handoff", "digest")}
                    preview["receipt_digest"] = digest(receipt)
                else:
                    preview = {key: record.get(key) for key in ("assignment_id", "revision")}
                print(json.dumps(preview, ensure_ascii=False), file=terminal_out)
            if record.get("action") == "project_graph_scope":
                print(json.dumps(dict(include=["."], exclude=record.get("exclude", "preserve current exclusions"),
                                      expected_scope_digest=record.get("expected_scope_digest"),
                                      private_sources="preserve existing exact grants"), ensure_ascii=False), file=terminal_out)
            if record.get("action") == "goal":
                goal = record.get("goal")
                if isinstance(goal, dict) and "advisory_ref" in goal:
                    print(json.dumps({key: goal.get(key) for key in ("advisory_ref", "object_ref", "artifact_revision",
                                                                    "targets", "completion_checks", "permitted_operations")},
                                     ensure_ascii=False), file=terminal_out)
            elif record.get("action") == "goal_advice_withdraw":
                print(json.dumps(record.get("advisory_ref"), ensure_ascii=False), file=terminal_out)
            print(f"Type {confirmation} to record this local owner decision: ", end="", file=terminal_out, flush=True)
            require(terminal_in.readline().strip() == confirmation, "owner decision confirmation failed")
    except OSError as error:
        raise ValueError("owner decision requires an interactive local terminal") from error


def _hook_session(store, event):
    """Bind the host session only on a live callback within the selected project."""
    from .incidents import _identifier

    session = event.get("session_id")
    if (store.session is not None or not _identifier(session)
            or event.get("hook_event_name") not in (
                "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop", "SubagentStart")
            or any(event.get(flag) is True for flag in ("replay", "inspection", "simulation"))):
        return store
    try:
        directory = Path(event.get("cwd", Path.cwd()))
        if directory.is_absolute() and directory.resolve(strict=True).is_relative_to(store.project) and directory.is_dir():
            return Store(store.project, session=session)
    except (OSError, ValueError, TypeError):
        pass
    return store


def invoke(store, args):
    """Read standard input for one command, ask for a confirmation and call the operation."""
    action = args.action
    if action == "hook":
        event = args.hook_event if hasattr(args, "hook_event") else read()
        from . import disclosure, incidents

        if isinstance(event, dict) and event.get("hook_event_name") == "SubagentStart":
            from .session_start import subagent_context

            return subagent_context(event)
        if incidents.capture_host_result(store, event):
            return {}
        valid_prompt = (isinstance(event, dict) and event.get("hook_event_name") == "UserPromptSubmit"
                        and isinstance(event.get("prompt"), str))
        live = valid_prompt and not any(event.get(flag) is True for flag in ("replay", "inspection", "simulation"))
        automatic = live and (store.base / "project-graph-policy.json").is_file()
        token = _PROMPT_REFRESH_STOP.set(False if automatic else None)
        try:
            capabilities = event.get("host_capabilities") if live else None
            with disclosure.prompt_delivery(live=live, capabilities=capabilities, defer=True):
                if live:
                    disclosure.invalidate(store)
                try:
                    captured = incidents.capture_hook(store, event, prompt_hook, operations.hook_size) if live else None
                    reply = captured if captured is not None else prompt_hook(store, event)
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    if not valid_prompt:
                        raise
                    reply = None
                if (_PROMPT_REFRESH_STOP.get() is False and isinstance(reply, dict)
                        and reply.get("decision") != "block"):
                    from . import project_inventory

                    project_inventory.refresh_from_prompt_hook(store)
                budget, _ = disclosure.hook_limits()
                try:
                    if reply is not None and operations.hook_size(reply) <= budget:
                        published = disclosure.publish_rendered(store, reply)
                        if operations.hook_size(published) <= budget:
                            return published
                except (OSError, ValueError, TypeError):
                    pass
                if isinstance(reply, dict) and reply.get("decision") == "block":
                    fallback = dict(decision="block", reason="The host limit omits the control details.")
                    return fallback if operations.hook_size(fallback) <= budget else {}
                if valid_prompt:
                    prompt, offsets = incidents.user_text_with_offsets(event["prompt"])
                    return operations.writer_fallback(store, prompt, "The hook could not deliver full guidance.",
                                                      source_offsets=offsets, source_length=len(event["prompt"]))
                return {}
        finally:
            _PROMPT_REFRESH_STOP.reset(token)
    given = {name: value for name, value in vars(args).items() if name not in ("action", "session")}
    if action == "control":
        given["data"] = read() if given.get("record") else None
    elif action == "plan":
        given["data"] = read() if given.get("case") is None else None
    elif action == "recall":
        continuation = any(given.get(field) is not None
                           for field in ("continuation", "operation_version", "group", "record", "records", "detail"))
        if continuation and not given.get("source"):
            given.pop("source", None)
        if given.get("text") == "-" and not continuation:
            given["text"] = read_input(sys.stdin)
    elif action == "capture":
        given["reply"] = read_input(sys.stdin) if given["mode"] == "check" else None
    elif action == "record":
        given["data"] = read_exact()
    elif any(item["name"] == "data" for item in interface.offered(interface.find(action), "terminal")):
        given["data"] = read()
    if action == "decide" and "action" in given["data"]:
        confirm_owner(given["data"])
        if given["data"]["action"] in ("discussion_consent", "discussion_withdraw"):
            from .delegation import record_discussion

            return record_discussion(store, given["data"])
        if given["data"]["action"] == "project_graph_scope":
            from .project_graph import configure_all_tracked

            decision = given["data"]
            fields = {"action", "event_id", "expected_scope_digest"}
            require(fields <= decision.keys() <= fields | {"exclude"}, "invalid project graph scope decision")
            text(decision["event_id"], strict=True)
            result = configure_all_tracked(store, expected=decision["expected_scope_digest"], exclude=decision.get("exclude"))
            return dict(project_graph_scope=result, event_id=decision["event_id"], selection="manual refresh required")
        if given["data"]["action"] in ("handoff_issue", "handoff_withdraw"):
            from .delegation import record_handoff

            return record_handoff(store, given["data"])
        return operations.record_conflict_decision(store, given["data"], origin="operator")
    return interface.call(store, action, given, side="terminal")


def slash_arguments(argv):
    """Read the form `eng_sk /eng_sk_status` from each start point, as the installed program does."""
    start = 2 if argv[:1] == ["--session"] else 0
    head, rest = argv[:start], argv[start:]
    if rest[:1] == ["/eng_sk_knowledge"] and rest[-1:] == ["--record"]:
        return [*head, "control", " ".join(rest[:-1]), "--record"]
    if rest[:1] in ([catalogue.DREAMON_SLASH], ["/dreamon"]):
        return [*head, "control", shlex.join(rest)]
    if not rest or not rest[0].startswith("/eng_sk_"):
        return argv
    return [*head, "plan", *rest[1:]] if rest[0] == "/eng_sk_plan" else [*head, "control", " ".join(rest)]


def exit_code(action, value):
    """Return 1 for a request without a usable result, and for a status of such a request."""
    return int(interface.failed(action, value))


VALUE_TYPES = {"integer": int, "count": reference_count}


def add_input(target, item, needed):
    """Add one input of the contract as an argument or an option."""
    more = {key: item[key] for key in ("choices", "default") if key in item}
    if "help" in item:
        more["help"] = item["help"].replace("%", "%%")
    kind = item.get("type")
    if kind in VALUE_TYPES:
        more["type"] = VALUE_TYPES[kind]
    if kind == "flag":
        more["action"] = "store_true"
    elif item.get("repeat"):
        more["action"] = "append"
    if item.get("argument"):
        target.add_argument(item["name"], **more, **({} if needed else {"nargs": "?"}))
        return
    if "nargs" in item:
        more.update(nargs=item["nargs"], metavar=tuple(item["metavar"]))
    target.add_argument(item["option"], required=needed, **more)


def command_parser():
    """Build the parser of each command from the operation contracts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session")
    commands = parser.add_subparsers(dest="action", required=True)
    for name, row in interface.known().items():
        terminal = interface.form(row, "terminal")
        if not terminal.get("command", "").startswith("eng_sk "):
            continue
        version_help = interface.version_help(row, "terminal")
        command = commands.add_parser(name, help=row.get("summary", "").replace("%", "%%"),
                                      **({"epilog": version_help} if version_help else {}))
        if terminal.get("parser") == "own":
            continue
        needed, exclusive = interface.required(row, "terminal"), {}
        for item in interface.offered(row, "terminal"):
            if not (item.get("argument") or item.get("option")):
                continue  # The command reads it from standard input.
            target = command
            if group := item.get("exclusive"):
                target = exclusive.get(group) or exclusive.setdefault(group, command.add_mutually_exclusive_group())
            add_input(target, item, item["name"] in needed)
    return parser


def _hook_event(args):
    event = getattr(args, "hook_event", None)
    return event if isinstance(event, dict) else {}


def hook_failure(args, reason):
    """Reply to a failed hook. The user sees a notice for a prompt. No other event gets a reply."""
    if _hook_event(args).get("hook_event_name") == "UserPromptSubmit":
        print(json.dumps(dict(systemMessage=f"Engineering Skills hook unavailable: {reason}"), ensure_ascii=False))


def main(argv=None, *, dreamon_host=None):
    process_entry = argv is None
    tool_use_id = os.environ.pop("ENGINEERING_SKILLS_TOOL_USE_ID", None) if process_entry else None
    raw_args = sys.argv[1:] if process_entry else list(argv)
    first = 2 if raw_args[:1] == ["--session"] else 0
    direct_dreamon = raw_args[first:first + 1] == [catalogue.DREAMON_SLASH]
    if direct_dreamon and raw_args[first + 1:first + 3] == ["run", "--wave-11"]:
        from .wave_closure import command

        try:
            receiver = raw_args[1] if first else None
            receipt = command(Store(session=receiver), raw_args[first + 3:], host=dreamon_host)
        except (OSError, ValueError, TypeError, KeyError) as error:
            record_stop(error)
            print(json.dumps(dict(status="BLOCKED", reason=str(error))))
            return 1
        print(json.dumps(receipt, ensure_ascii=False))
        return 0
    argv = slash_arguments(raw_args)
    if argv[:1] == ["benchmark"]:
        from .benchmark.commands import main as benchmark

        return benchmark(argv[1:])
    if argv[:1] == ["kb-stats"]:
        from .benchmark.kb import main as kb_stats

        return kb_stats(argv[1:])
    args = command_parser().parse_args(argv)
    span = token = wire = store = None
    failed = observed = False
    contexts = ExitStack()
    try:
        if args.action == "hook":       # a hook waits for a server for hook_seconds only
            contexts.enter_context(in_hook())
        # The contract belongs to the package. It needs no project and no journal.
        store = None if args.action == "contract" else Store(session=args.session)
        if args.action == "record" and dreamon_host is not None:
            store.dreamon_host = dreamon_host
        if args.action == "menu":
            return menu(store)
        if args.action == "mcp":
            action_mcp.serve(store)
            return 0
        command = catalogue.parse(args.command) if direct_dreamon else None
        inspection = (command and command.effect == "read" or args.action == "capture"
                      and args.mode in ("status", "todo") or args.action == "control" and not command)
        if store is not None and not inspection:
            incoming = hook_error = None
            if args.action == "hook" and store.session is None:
                # The registered launcher has no --session. Read once before the start receipt.
                try:
                    incoming = sys.stdin.read()
                    args.hook_event = read_exact(incoming)
                    store = _hook_session(store, args.hook_event)
                except (OSError, ValueError) as error:
                    hook_error = error
            span = Boundary(store, "hook" if args.action == "hook" else "cli",
                            "dreamon" if direct_dreamon else args.action, incoming=incoming, single_process=process_entry)
            if args.session and span.channel == "cli":
                span.tool_use_id = tool_use_id
            span.metric("argument_bytes", sum(len(arg.encode("utf-8", "surrogatepass")) for arg in raw_args), "bytes")
            span.pin_request(getattr(args, "request_id", None))
            token = span.bind()
            if hook_error is not None:
                raise hook_error
        if command and command.dreamon_args is not None:
            manual = False
            if (dreamon_loop(command) and process_entry and sys.stdin.isatty() and sys.stderr.isatty()):
                if not confirm_dreamon(command, file=sys.stderr):
                    print(json.dumps(dict(status="CANCELLED")))
                    return 1
                manual = True
            terminal = dreamon_host is None and process_entry and sys.stdin.isatty() and sys.stdout.isatty()
            value = dreamon_command(store, command, manual=manual, host=dreamon_host, helpers=not terminal,
                                    deliver=deliver_dreamon_iteration if manual else None)
            if terminal:
                value = terminal_helpers(store, command, value)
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
        wire = json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n"
        if value == {} and _hook_event(args).get("hook_event_name") == "SubagentStart":
            wire = ""
        print(wire, end="")
        failed = exit_code(args.action, value)
        # A host reads exit code 2 of a hook as a block of the prompt or as an order to continue after Stop.
        return 0 if args.action == "hook" else failed
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        ImportError,
        subprocess.SubprocessError,
    ) as exc:
        record_stop(exc)
        diagnostic = operations.safe_failure(
            exc,
            operation=getattr(args, "operation", None) if args.action in {"prepare", "execute"} else None,
            request_id=getattr(args, "request_id", None),
            source="stdin" if args.action in {"prepare", "execute"} else None,
        )
        from .flags import refusal

        diagnostic.update(refusal(exc, input_source="stdin" if span is not None and
                                  "request_wire_bytes" in span.metrics else None,
                                  store=store, request_id=getattr(args, "request_id", None)))
        failed = True
        observed = getattr(exc, "_engsk_observed", False)
        wire = json.dumps(diagnostic) + "\n"
        print(wire, file=sys.stderr, end="")
        if args.action != "hook":
            return 2
        hook_failure(args, diagnostic.get("reason"))
        return 0
    except Exception as exc:
        if args.action != "hook":
            raise
        failed = True
        print(f"engineering hook: {type(exc).__name__}", file=sys.stderr)
        hook_failure(args, type(exc).__name__)
        return 0
    finally:
        if span is not None:
            span.finish(wire, failed or sys.exc_info()[0] is not None, token=token,
                        observed=observed, request_id=getattr(args, "request_id", None))
        contexts.close()


if __name__ == "__main__":
    raise SystemExit(main())

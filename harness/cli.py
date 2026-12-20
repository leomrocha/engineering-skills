"""Operator entry point for the engineering harness."""

import argparse
import json
import subprocess
import sys
from . import action_mcp, dispatch, operations, policy, providers, registry
from .state import Store, require


def control(store, command, record=None):
    group, action, key = policy.parse_control(command, origin="operator")
    with store.transaction() as state:
        if group in policy.ORDERS:
            return policy.change(store, state, group, action)
        if group in policy.GROUPS:
            return providers.catalogue(state, group, action, key, record)
        if group == "usage":
            return dispatch.usage(state)
        effective = policy.resolve(store, state)
        routes = {
            k: providers.eligibility(state, effective, k) for k in state["models"]
        }
        if group == "refresh":
            previous = state.get("availability", {})
            current = {k: r["exclusions"] for k, r in routes.items()}
            state["availability"] = current
            return dict(
                changed=[k for k in current if previous.get(k) != current[k]],
                routes=routes,
            )
        return routes


def read():
    value = json.load(sys.stdin)
    require(type(value) is dict, "supply one JSON object")
    return value


def plan_request(store, value):
    from .planning import case_request, plan

    with store.transaction() as state:
        require(policy.resolve(store, state)["harness"], "harness off")
    return plan(case_request(store.project, value))


def invoke(store, args):
    action = args.action
    if action in ("decide", "stage-check", "stage-result"):
        return {
            "decide": operations.decide,
            "stage-check": operations.stage_check,
            "stage-result": operations.stage_result,
        }[action](store, read())
    if action == "control":
        return control(store, args.command, read() if args.record else None)
    if action == "plan":
        return plan_request(store, read() if args.case is None else args.case)
    if action == "hook":
        from .planning import COMMAND, prompt_argument

        event = read()
        require(
            event["hook_event_name"] == "UserPromptSubmit",
            "expected direct prompt hook",
        )
        prompt = event["prompt"]
        if prompt == COMMAND or (
            prompt.startswith(COMMAND)
            and prompt[len(COMMAND) : len(COMMAND) + 1].isspace()
        ):
            try:
                argument = prompt_argument(prompt)
                if isinstance(argument, str) and not argument.endswith(".json"):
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
            policy.parse_control(prompt, origin="operator")
        except ValueError:
            if prompt.startswith("/eng_sk_"):
                return dict(
                    decision="block", reason="unknown control or invalid arguments"
                )
            return operations.prompt_route(store, prompt, event.get("task_context"))
        return dict(
            decision="block",
            reason=json.dumps(control(store, prompt), ensure_ascii=False),
        )
    if action == "evaluate":
        return operations.evaluate_resource(
            store,
            dict(
                id=args.resource,
                kb=args.kb,
                rev=args.revision,
                snapshot=args.snapshot,
                scope=args.scope,
            ),
            read(),
        )
    if action == "report":
        from .reporting import report

        with store.transaction() as state:
            require(policy.resolve(store, state)["harness"], "harness off")
        return report(read())
    if action == "route":
        return operations.route(args.role, args.mode)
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
        with store.transaction() as state:
            return dict(
                policy=policy.resolve(store, state),
                active=state["active"],
                history=state["history"],
                jobs={key: v["status"] for key, v in state["jobs"].items()},
            )
    if action in ("prepare", "execute"):
        job = operations.prepare(store, args.operation, read())
        if action == "execute" and job["status"] == "PENDING":
            return operations.run(store, job["request_id"])
        return job
    if action == "resume":
        return operations.run(store, args.request_id, resume=True)
    return operations.job_action(store, action, args.request_id)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session")
    commands = parser.add_subparsers(dest="action", required=True)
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
    commands.add_parser("report", help="check and render supplied evidence on stdin")
    commands.add_parser(
        "plan", help="compare decision routes from JSON on stdin"
    ).add_argument("case", nargs="?", help="project-relative JSON case")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("resource")
    evaluate.add_argument("--kb", default="engineering")
    evaluate.add_argument("--revision", type=int, required=True)
    evaluate.add_argument("--snapshot", required=True)
    evaluate.add_argument("--scope", required=True)
    route = commands.add_parser("route")
    route.add_argument("role")
    route.add_argument(
        "--mode", choices=("wait", "discussion", "local-retrieval"), default="wait"
    )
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
    for action in ("status", "resume", "recover", "cancel"):
        commands.add_parser(action).add_argument("request_id")
    args = parser.parse_args(argv)
    try:
        store = Store(session=args.session)
        if args.action == "mcp":
            action_mcp.serve(store)
            return 0
        value = invoke(store, args)
        print(json.dumps(value, ensure_ascii=False, allow_nan=False))
        if args.action == "evaluate":
            return 0 if value["applicable"] else 1
        return (
            1
            if value.get("status")
            in ("FAILED", "BLOCKED", "UNKNOWN", "HELD", "QUARANTINED")
            else 0
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        ImportError,
        subprocess.SubprocessError,
    ) as exc:
        print(json.dumps(dict(status="BLOCKED", reason=str(exc))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

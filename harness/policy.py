"""Parse complete direct operator orders and evaluate effective policy at each effect."""

import json
import os
from pathlib import Path
import re
from .state import digest, require, text

ORDERS = {
    "harness": ("ENGINEERING HARNESS", ["on", "off", "status"]),
    "llm": ("ENGINEERING LLM", ["on", "off", "status", "local", "host", "stop"]),
    "vpn": ("VPN CHECK", ["on", "off", "status"]),
}
GROUPS = ("providers", "services", "models")
VIEWS = ("routing", "usage", "refresh")


def parse_control(line, *, origin):
    require(origin == "operator", "only a direct operator may change controls")
    text(line)
    for name, (prefix, actions) in ORDERS.items():
        for action in actions:
            natural = action.upper() + (" ONLY" if action in ("local", "host") else "")
            if (
                line == f"/eng_sk_{name} {action}"
                or line.upper() == f"{prefix} {natural}"
            ):
                return name, action, None
    for name in VIEWS:
        if line == f"/eng_sk_{name}" or line.upper() == "LLM " + name.upper():
            return name, "show", None
    for name in GROUPS:
        if (
            line in (f"/eng_sk_{name}", f"/eng_sk_{name} list")
            or line.upper() == "LLM " + name.upper()
        ):
            return name, "list", None
        for action in ("add", "enable", "disable"):
            for prefix in (
                f"/eng_sk_{name} {action}",
                f"LLM {action.upper()} {name[:-1].upper()}",
            ):
                source = line if prefix.startswith("/") else line.upper()
                if action == "add" and source == prefix:
                    return name, action, None
                if action != "add" and source.startswith(prefix + " "):
                    return name, action, text(line[len(prefix) + 1 :])
    raise ValueError("unknown engineering control or arguments")


def resolve(store, state):
    settings = dict(harness=True, llm=False, vpn=False, location="any")
    settings.update(state["preferences"])
    if store.session:
        settings.update(state["sessions"].get(store.session, {}))
    restrictions = []
    pins = {}
    locations = {"local", "host", "lan", "external"}
    stage_control = None
    for path in (
        Path("/etc/engineering-skills/policy.json"),
        store.project / ".engineering-skills/policy.json",
        *(p / "AGENTS.md" for p in (store.project, *store.project.parents)),
    ):
        if not path.exists() and not path.is_symlink():
            continue
        data = path.read_bytes()
        pins[str(path)] = digest(data)
        if path.name == "AGENTS.md":
            rules = {
                "require_vpn": bool(
                    re.search(
                        r"\b(?:connect (?:the )?VPN|VPN (?:check |confirmation )?(?:is )?(?:mandatory|required)|require (?:the )?VPN|confirm (?:the )?VPN)\b",
                        " ".join(data.decode().split()),
                        re.I,
                    )
                )
            }
        else:
            rules = json.loads(data)
            require(
                type(rules) is dict
                and not rules.keys()
                - {
                    "require_vpn",
                    "deny_llm",
                    "require_harness",
                    "locations",
                    "stage_control",
                },
                "invalid policy",
            )
            if "stage_control" in rules:
                info = path.stat()
                require(
                    path.resolve() == path
                    and info.st_uid in (0, os.getuid())
                    and not info.st_mode & 0o022,
                    "untrusted stage policy",
                )
                require(stage_control is None, "choose one trusted stage policy")
                stage_control = rules["stage_control"]
                require(
                    type(stage_control) is dict
                    and type(stage_control.get("operator_uid")) is int
                    and isinstance(stage_control.get("project"), str)
                    and isinstance(stage_control.get("journal"), str)
                    and Path(stage_control["journal"]).is_absolute()
                    and type(stage_control.get("governed_operations")) is dict
                    and all(
                        mode in {"local", "cad", "model"}
                        for mode in stage_control["governed_operations"].values()
                    ),
                    "invalid stage policy",
                )
            if "locations" in rules:
                require(type(rules["locations"]) is list, "invalid locations")
                locations.intersection_update(rules["locations"])
        for rule, name, value in (
            ("require_vpn", "vpn", True),
            ("deny_llm", "llm", False),
            ("require_harness", "harness", True),
        ):
            require(type(rules.get(rule, False)) is bool, "invalid policy flag")
            if rules.get(rule):
                settings[name] = value
                restrictions.append(dict(rule=rule, source=str(path)))
    if settings["location"] != "any":
        locations.intersection_update([settings["location"]])
    if not settings["harness"]:
        settings["llm"] = False
    settings.update(
        locations=sorted(locations),
        restrictions=restrictions,
        project=store.key,
        actor=store.actor,
        session=store.session,
        generation=state["generation"],
        enforcement="launcher only",
        rule_files=pins,
    )
    if stage_control is not None:
        settings["stage_control"] = stage_control
    settings["revision"] = digest(settings)
    return settings


def change(store, state, name, action):
    if action != "status":
        target = (
            state["sessions"].setdefault(store.session, {})
            if store.session
            else state["preferences"]
        )
        if action in ("local", "host"):
            target["location"] = action
        else:
            target[name] = action == "on"
            if not store.session:
                for overrides in state["sessions"].values():
                    overrides.pop(name, None)
        if action in ("local", "host") and not store.session:
            for overrides in state["sessions"].values():
                overrides.pop("location", None)
        state["generation"] += 1
        if action in ("off", "stop") and name in ("llm", "harness"):
            for attempt in state["attempts"].values():
                if store.session and attempt["session"] != store.session:
                    continue
                if attempt["status"] in ("PENDING", "CLAIMED"):
                    attempt.update(status="HELD", reservation=0)
                if action == "stop" and attempt["status"] == "SENT":
                    attempt["cancel_requested"] = True
    return dict(
        policy=resolve(store, state),
        outstanding=[
            dict(
                attempt_id=k,
                status=v["status"],
                cancel_requested=v.get("cancel_requested", False),
            )
            for k, v in state["attempts"].items()
            if v["status"] in ("SENT", "UNKNOWN", "HELD")
        ],
    )


def confirm(store, state, scope):
    state["confirmations"][digest([store.session, text(scope)])] = resolve(
        store, state
    )["revision"]


def require_research(store, state, scope):
    policy = resolve(store, state)
    if policy["vpn"]:
        require(
            state["confirmations"].get(digest([store.session, text(scope)]))
            == policy["revision"],
            "confirm VPN for this research scope",
        )

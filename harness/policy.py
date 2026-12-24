"""Parse complete direct operator orders and evaluate effective policy at each effect."""

import json
import os
from pathlib import Path
import re
from .state import digest, require, text

from . import commands

# These views preserve the public policy parser's existing family groupings.
ORDERS = {
    name: (family["routes"][0]["aliases"][0].rsplit(" ", 1)[0],
           [route["action"] for route in family["routes"]])
    for name, family in commands.FAMILIES.items() if family["handler"] == "policy"
}
GROUPS = tuple(name for name, family in commands.FAMILIES.items() if family["handler"] == "registry")
VIEWS = tuple(name for name in commands.FAMILIES if name in {"routing", "usage", "refresh"})


def parse_control(line, *, origin):
    require(origin == "operator", "only a direct operator may change controls")
    command = commands.parse(line)
    return command.family, command.action, command.argument


SYSTEM_POLICY = Path("/etc/engineering-skills/policy.json")


def json_rule_paths(store):
    return SYSTEM_POLICY, store.project / ".engineering-skills/policy.json"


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
        *json_rule_paths(store),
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


def resolve_decision_rule(state, *, project, domain, operation, field, purpose,
                          conditions=None, now=None):
    """Return the latest active exact-field owner rule and its source revision."""
    import time

    conditions = {} if conditions is None else conditions
    now = time.time() if now is None else now
    matched = []
    for revisions in state.get("decision_rules", {}).values():
        for item in revisions:
            rule = item.get("rule", {})
            if not item.get("active"):
                continue
            if any(rule.get(key) != value for key, value in
                   (("project", project), ("domain", domain), ("operation", operation),
                    ("field", field), ("purpose", purpose))):
                continue
            expiry = rule.get("expiry")
            if isinstance(expiry, (int, float)) and expiry <= now:
                continue
            if any(conditions.get(key) != value for key, value in rule.get("conditions", {}).items()):
                continue
            if any(all(conditions.get(key) == value for key, value in exclusion.items())
                   for exclusion in rule.get("exclusions", [])):
                continue
            matched.append(item)
    if not matched:
        return dict(rule=None, matches=[], reason="no active applicable project rule")
    if len(matched) != 1:
        return dict(rule=None, matches=matched,
                    reason="multiple current rules match; owner decision required")
    return dict(rule=matched[0]["rule"], matches=matched,
                reason="one current rule matches the exact typed field and conditions")


def rule_applicability(rule, given, conditions, *, objects=None, now):
    """Compare one owner rule with a request that can leave values out.

    `given` holds project, domain, operation and purpose; None marks a value that the request does not give.
    `objects` gives the match of a named object with the request. Return None when the rule does not apply, or the list
    of the values that decide it and that the request does not give. An empty list means that the rule applies.
    """
    expiry = rule.get("expiry")
    if isinstance(expiry, (int, float)) and expiry <= now:
        return None
    defaults = {"domain": "engineering", "purpose": "unspecified"}
    missing = []
    for key in ("project", "domain", "operation", "purpose"):
        if given.get(key) is None:
            if rule.get(key) != defaults.get(key, object):
                missing.append(key)
        elif rule.get(key) != given[key]:
            return None

    def compare(key, value):
        """Return True or False, or None and the name of the value that decides."""
        if key == "object" and objects is not None:
            match = objects[value] if isinstance(value, str) else None
            if match is None:
                return False, None
            return (True, None) if match["rank"] < 2 else (None, f"object ({match['reason']})")
        if conditions.get(key) is None:
            return (None, key) if value is not None else (True, None)
        return conditions[key] == value, None

    for key, value in rule.get("conditions", {}).items():
        equal, name = compare(key, value)
        if equal is False:
            return None
        if equal is None:
            missing.append(name)
    for exclusion in rule.get("exclusions", []):
        results = [compare(key, value) for key, value in exclusion.items()]
        if any(equal is False for equal, _ in results):
            continue
        if all(equal for equal, _ in results):
            return None
        missing += [name for equal, name in results if equal is None]
    return list(dict.fromkeys(missing))


def change(store, state, name, action):
    if action != "status":
        key = "location" if action in ("local", "host") else name
        value = action if key == "location" else action == "on"
        selected = state["sessions"].get(store.session, {}) if store.session else state["preferences"]
        default = {"harness": True, "llm": False, "vpn": False, "location": "any"}[key]
        current = selected.get(key, state["preferences"].get(key, default))
        overrides = [entry for entry in state["sessions"].values() if key in entry] if not store.session else []
        changed = current != value or bool(overrides)
        if changed:
            target = state["sessions"].setdefault(store.session, {}) if store.session else state["preferences"]
            target[key] = value
            for entry in overrides:
                entry.pop(key)
        should_hold = action == "stop" or (
            action == "off" and name in ("llm", "harness") and not resolve(store, state)[name]
        )
        if should_hold:
            for attempt in state["attempts"].values():
                if store.session and attempt["session"] != store.session:
                    continue
                if attempt["status"] in ("PENDING", "CLAIMED"):
                    attempt.update(status="HELD", reservation=0)
                    changed = True
                if action == "stop" and attempt["status"] == "SENT" and not attempt.get("cancel_requested"):
                    attempt["cancel_requested"] = True
                    changed = True
        if changed:
            state["generation"] += 1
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

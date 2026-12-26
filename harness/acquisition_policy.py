"""Resolve acquisition controls from a trusted project snapshot immediately before each effect.

The caller supplies current project settings, never settings from a candidate or prompt.
Example: {"project":"shop", "mode":"manual", "effects":{"stage":"ask"},
          "sources":["manual-01"], "limits":{"seconds":20}, "approvals":{KEY:["stage"]}}.
Use key(request) for KEY. A changed scope requires a new approval. Refusals use the
same mapping. The caller retains earlier decisions and supplies current decisions here.
The optional disciplines and kbs maps restrict project settings by exact name.
Each layer can deny effects with denied, restrict sources, reduce limits or require
approval. Effects default to off. A project can select ask, off, manual, dreamon or
on-demand. A DreamOn restriction excludes foreground search at every policy layer.

Only search uses external and network. Both must hold. The caller also checks host,
delegation, privacy, licensing and network policy. A positive decision covers one
effect only. It never authorizes execution of retrieved material. The caller serializes
the check with the effect, accounts for pending reservations in spent and enforces
remaining limits at the worker. Units are seconds, tokens, calls and cost in the
project's stated currency. A request can cap an effect in estimate[effect]. A local
operation consumes elapsed time but no provider budget unless its estimate says so.
"""
from math import isfinite

from .state import digest

EFFECTS = ("diagnose", "queue", "search", "stage", "ingest", "index", "authority", "procedure")
TRIGGERS = ("manual", "dreamon", "on-demand")
MODES = ("off", "ask", *TRIGGERS)
ACCESS = ("off", "ask", "auto")
RESOURCES = ("seconds", "calls", "tokens", "cost")
SCOPE = ("project", "discipline", "kb", "requirement", "question", "target")


def _name(value):
    return isinstance(value, str) and bool(value.strip())


def _names(values):
    return isinstance(values, list) and all(_name(name) for name in values)


def _amount(unit, value):
    return (unit in RESOURCES and (type(value) is int or
            (unit in ("seconds", "cost") and type(value) is float and isfinite(value))) and value >= 0)


def key(request):
    """Match the exact work, independently of source order, pagination or trigger."""
    scope = {k: request.get(k) for k in (*SCOPE, "conditions", "revision", "estimate", "expected_claim")}
    if request.get("date") is not None:
        scope["date"] = request["date"]
    sources = request.get("sources")
    scope["sources"] = sorted(set(sources)) if _names(sources) else sources
    return digest(scope)


def _layers(settings, request, errors):
    yield "project", settings
    for group, field in (("disciplines", "discipline"), ("kbs", "kb")):
        scopes = settings.get(group, {})
        name = request.get(field)
        if not isinstance(scopes, dict) or not _name(name) or not isinstance(scopes.get(name, {}), dict):
            errors.append("invalid " + field + " policy")
        elif name in scopes:
            yield field, scopes[name]


def resolve(settings, request):
    """Intersect grants. Return the effective inputs and the rules that narrowed them."""
    if not isinstance(settings, dict):
        settings = {}
    if not isinstance(request, dict):
        request = {}
    errors, restrictions, origins = [], [], {}
    revision = request.get("revision")
    if not all(_name(request.get(k)) for k in SCOPE) or settings.get("project") != request.get("project"):
        errors.append("missing scope or wrong project")
    if not (_name(revision) or type(revision) is int and revision > 0) or not isinstance(request.get("conditions"), dict):
        errors.append("missing revision or conditions")
    if not _names(request.get("sources")):
        errors.append("invalid request sources")
    try:
        if not request.get("key") or request["key"] != key(request):
            errors.append("stale request key")
    except (TypeError, ValueError, RecursionError, OverflowError):
        errors.append("invalid request scope")

    mode = settings.get("mode", "ask")
    origins["mode"] = "project" if "mode" in settings else "default"
    effects = dict.fromkeys(EFFECTS, "off")
    limits, sources = {}, set()
    switches = {"external": False, "network": False}
    approved, refused = set(), set()
    need_acceptance = False
    dreamon_search = False
    for name, layer in _layers(settings, request, errors):
        selected = layer.get("mode", mode)
        if selected not in MODES:
            errors.append("invalid mode at " + name)
            selected = "off"
        need_acceptance |= selected == "ask"
        dreamon_search |= selected == "dreamon"
        if mode not in MODES or selected == "off":
            mode, origins["mode"] = "off", name
        elif selected != mode and mode != "off":
            # Two incompatible automatic triggers share only their manual route.
            mode = "manual" if mode != "ask" and selected != "ask" else "ask"
            origins["mode"] = name
            restrictions.append(name + " limits automatic triggers")
        for field in switches:
            value = layer.get(field, switches[field])
            if type(value) is not bool:
                value = False
            if name == "project" or (switches[field] and not value):
                switches[field] = value
                origins[field] = name
        if "sources" in layer:
            allowed = layer["sources"]
            if not _names(allowed):
                errors.append("invalid source list at " + name)
                allowed = []
            if name == "project":
                sources = set(allowed)
            else:
                sources.intersection_update(allowed)
                restrictions.append(name + " limits sources")
            origins["sources"] = name
        rules, denied = layer.get("effects", {}), layer.get("denied", [])
        if not isinstance(rules, dict) or not _names(denied) or (set(rules) | set(denied)) - set(EFFECTS):
            errors.append("invalid effects at " + name)
            continue
        for effect in EFFECTS:
            value = "off" if effect in denied else rules.get(effect, effects[effect])
            if value not in ACCESS:
                value = "off"
                restrictions.append(name + " has invalid access for " + effect)
            if name == "project" or ACCESS.index(value) < ACCESS.index(effects[effect]):
                effects[effect] = value
                origins[effect] = name if effect in rules or effect in denied else "default"
            if effect in denied or (name != "project" and effect in rules):
                restrictions.append(f"{name} limits {effect} to {effects[effect]}")
        values = layer.get("limits", {})
        if not isinstance(values, dict):
            errors.append("invalid limits at " + name)
            continue
        for unit, bound in values.items():
            if not _amount(unit, bound):
                errors.append("invalid resource limit at " + name)
            elif unit not in limits or bound < limits[unit]:
                limits[unit], origins[unit] = bound, name
                if name != "project":
                    restrictions.append(name + " limits " + unit)
        for field, decisions in (("approvals", approved), ("refusals", refused)):
            records = layer.get(field, {})
            ident = request.get("key")
            if not isinstance(records, dict) or not _name(ident) or not _names(records.get(ident, [])):
                errors.append("invalid " + field + " at " + name)
            else:
                decisions.update(records.get(ident, []))
    if need_acceptance and effects["search"] == "auto":
        effects["search"] = "ask"
        origins["search"] = origins["mode"]
        restrictions.append("ask requires explicit search approval")
    return dict(mode=mode, effects=effects, sources=sorted(sources), limits=limits,
                approvals=sorted(approved), refusals=sorted(refused), origins=origins,
                restrictions=restrictions, errors=errors, dreamon_search=dreamon_search, **switches)


def check(settings, request, effect, trigger, spent):
    """Return one decision. Denial affects only the named effect."""
    policy = resolve(settings, request)
    remaining = {}

    def decision(reason=None):
        return dict(allowed=reason is None, reason=reason or "current policy permits this effect",
                    policy=policy, remaining=remaining)

    if policy["errors"]:
        return decision(policy["errors"][0])
    if effect not in EFFECTS or trigger not in TRIGGERS:
        return decision("unknown effect or trigger")
    mode = policy["mode"]
    if effect in policy["refusals"]:
        return decision("explicit refusal")
    if policy["effects"][effect] == "off":
        return decision("effect off")
    if effect == "queue":
        if mode != "dreamon":
            return decision("only DreamOn mode can queue research")
    elif effect != "diagnose":
        if mode == "off" or trigger not in ("manual", mode):
            return decision("mode excludes this trigger")
    if effect != "diagnose" and (not request["sources"] or not set(request["sources"]).issubset(policy["sources"])):
        return decision("source outside permitted scope")
    if effect == "search" and policy["dreamon_search"] and trigger != "dreamon":
        return decision("search requires a DreamOn investigation")
    if effect == "search" and not (policy["external"] and policy["network"]):
        return decision("external access unavailable")
    if policy["effects"][effect] == "ask" and effect not in policy["approvals"]:
        return decision("approval required")

    estimates = request.get("estimate", {})
    estimate = estimates.get(effect, {}) if isinstance(estimates, dict) else None
    if not isinstance(estimate, dict) or any(not _amount(k, v) for k, v in estimate.items()):
        return decision("invalid effect estimate")
    for unit, limit in policy["limits"].items():
        if effect != "search" and unit != "seconds" and unit not in estimate:
            continue
        used = spent.get(unit) if isinstance(spent, dict) else None
        if not _amount(unit, used):
            return decision("missing or invalid spent " + unit)
        left = limit - used
        remaining[unit] = left
        required = estimate.get(unit)
        if unit == "calls" and effect == "search":
            required = max(1, required or 0)
        if left < 0 or (not left and (required is None or unit == "seconds")) or (required is not None and required > left):
            return decision("budget exhausted for " + unit)
    return decision()

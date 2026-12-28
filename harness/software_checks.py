"""Reconcile software change impact, planned tests and observed assertions.

check() only reads evidence. The test runner calls observe() for its own trusted
callables. Neither a ticket nor an execution record can specify code to run.
"""
from collections import defaultdict
from unittest import SkipTest

from . import flags, planning
from .state import digest, require

PHASES = ("implementation", "installation", "packaging", "regression", "recovery")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _scope(item, ticket, *, legacy=False):
    sw = item["software"]
    fields = ("id", "discipline", "subject", "requirement", "method", "conditions", "procedure_id", "procedure_revision")
    software_fields = ("revision", "dependencies", "changed", "inventory")
    if not legacy:
        software_fields += ("tickets",)
    return digest([*[item.get(k) for k in fields],
                   *[sw.get(k) for k in software_fields], ticket])


def observe(item, ticket_id, run_id, evidence, operation):
    """Run one local assertion function once, returning a revision-bound execution record."""
    tickets = [t for t in item["software"]["tickets"] if t["id"] == ticket_id]
    require(len(tickets) == 1 and _text(run_id) and _text(evidence), "need one ticket, run ID and evidence locator")
    ticket = tickets[0]
    require(item.get("discipline") == "software" and _text(ticket.get("test"))
            and getattr(operation, "__name__", None) == ticket["test"], "wrong test or discipline")
    require("expected" in ticket and ticket["expected"] is not None, "missing expected observation")
    row = dict(ticket=ticket_id, run=run_id, evidence=evidence, test=ticket["test"],
               scope=_scope(item, ticket), revision=item["software"]["revision"])
    try:
        actual = operation()
        digest(actual)
        row.update(state="ran", actual=actual)
    except SkipTest as exc:
        row.update(state="skipped", reason=str(exc))
    except Exception as exc:
        row.update(state="error", reason=type(exc).__name__)
    return dict(row, receipt=digest(row))


def owner_execution_ids(store):
    """Resolve complete registrations from the owner journal. Requests cannot set this inventory."""
    if store is None:
        return set()
    from .dreamon_evidence import registered_checks

    return {entry["execution"]["receipt"] for _, entry in registered_checks(store, store.snapshot())
            if "execution" in entry}


def route_inventory_check(store):
    """Derive the route section check scope from the package used by the local project."""
    from scripts import package

    manifest_path = package.route_path(store.project, "engineering-package.json", {"engineering-package.json"})
    manifest = package.read(manifest_path)
    component = package.ROUTE_SECTIONS
    revision = manifest["route_sections"]["sha256"]
    dependencies = sorted({"scripts/package.py", "engineering-package.json",
                           *(row["path"] for row in package.indexed_components(manifest).values())})
    callers = {component: dependencies, **{name: [] for name in dependencies}}
    scope = dict(component=component, requirement="Verify the package route section inventory matches its sources",
                 revision=revision, conditions={"operation": "verify_route_sections"}, dependencies=callers)

    def verify_route_sections():
        # A concurrent manifest change invalidates this exact operation.
        require(package.read(manifest_path) == manifest, "package manifest changed")
        verified = package.verify_route_sections(manifest, root=store.project)
        require(package.read(manifest_path) == manifest, "package manifest changed")
        return verified is not None

    ticket = dict(id="route-section-inventory", caller=component, phase="packaging",
                  test=verify_route_sections.__name__, expected=True)
    item = dict(id=ticket["id"], subject=component, discipline="software", requirement=scope["requirement"],
                conditions=scope["conditions"], software=dict(
                    revision=revision, dependencies=callers, changed=[component], tickets=[ticket],
                    inventory=dict(complete=True, revision=revision, evidence="engineering-package.json")))
    return scope, item, ticket["id"], verify_route_sections


def observe_route_inventory(store, observation_id, run_id):
    """Run the package route section check against the project files and retain its receipt."""
    from .dreamon_evidence import observe_check

    scope, item, ticket_id, operation = route_inventory_check(store)
    return observe_check(store, observation_id, scope, item, ticket_id, run_id, operation)


def _impact(sw, gaps):
    """Use the route impact reader for direct, indirect, diamond and cyclic dependencies."""
    graph, changed = sw.get("dependencies"), sw.get("changed")
    if not isinstance(graph, dict) or not graph:
        gaps.append("dependency graph")
        graph = {}
    if not isinstance(changed, list) or not changed or not all(map(_text, changed)):
        gaps.append("changed components")
        changed = []
    callers = defaultdict(set)
    nodes = set(changed)
    for caller, dependencies in graph.items():
        if not _text(caller) or not isinstance(dependencies, list) or not all(map(_text, dependencies)):
            gaps.append("invalid dependencies of " + str(caller))
            continue
        nodes.add(caller)
        for dependency in dependencies:
            nodes.add(dependency)
            callers[dependency].add(caller)
    for name in sorted(nodes - graph.keys()):
        gaps.append("missing dependency entry for " + name)
    stages = [dict(id=k, prerequisites=[], required_observations=[]) for k in sorted(nodes)]
    impacts = [dict(root=dict(stage_id=k), outcome="complete",
                    dependents=[dict(stage_id=v) for v in sorted(values)]) for k, values in callers.items()]
    direct = {caller for name in changed for caller in callers[name]}
    reached = planning.affected_stages(dict(stages=stages), {}, [dict(stage_id=k) for k in changed], impacts)
    return {r["stage"]: {"relation": "changed" if r["stage"] in changed else
                          "direct" if r["stage"] in direct else "indirect",
                          "roots": [cause["stage_id"] for cause in r["causes"]]} for r in reached}


def check(item, *, verified_executions=None):
    """Return software evidence only. A complete inventory names its source and revision."""
    item = _mapping(item)
    sw = _mapping(item.get("software"))
    gaps, checks, evidence = [], [], []
    for field in ("id", "subject", "requirement"):
        if not _text(item.get(field)):
            gaps.append("missing " + field)
    if item.get("discipline") != "software":
        gaps.append("software discipline mismatch")
    revision = sw.get("revision")
    if not _text(revision):
        gaps.append("software revision")
    if "revision" in item and item["revision"] != revision:
        gaps.append("software revision differs from requirement scope")
    inventory = _mapping(sw.get("inventory"))
    if inventory.get("complete") is not True or inventory.get("next") or inventory.get("remaining"):
        gaps.append("incomplete dependency traversal")
    if not _text(inventory.get("evidence")) or inventory.get("revision") != revision:
        gaps.append("missing or stale dependency evidence")
    validity = flags.validity(inventory, None if flags.unread_date(item.get("date")) else item.get("date"))
    if (validity.get("unread") or flags.unread_date(item.get("date"))
            or validity.get("validity") in ("EXPIRED", "NOT_YET_VALID")):
        gaps.append("dependency evidence validity")
    affected = _impact(sw, gaps)
    tickets = {}
    for raw in sw.get("tickets") if isinstance(sw.get("tickets"), list) else []:
        ticket = _mapping(raw)
        ident = ticket.get("id")
        if (not all(_text(ticket.get(k)) for k in ("id", "caller", "phase", "test"))
                or ticket.get("expected") is None or ticket["phase"] not in PHASES):
            gaps.append("incomplete ticket " + str(ident))
        elif ident in tickets:
            gaps.append("duplicate ticket " + ident)
            tickets[ident] = None
        else:
            tickets[ident] = ticket
    for ticket in tickets.values():
        if ticket and ticket["caller"] not in _mapping(sw.get("dependencies")):
            gaps.append("unlisted ticket caller " + ticket["caller"])
    tickets = {k: t for k, t in tickets.items() if t and t["caller"] in affected}
    for name in sorted(affected.keys() - {t["caller"] for t in tickets.values()}):
        gaps.append("no ticket for " + name)
    for phase in PHASES:
        if not any(t["phase"] == phase for t in tickets.values()):
            gaps.append("no ticket for " + phase)
    pins = {k: {_scope(item, t)} for k, t in tickets.items()}
    if verified_executions is None:
        for key, ticket in tickets.items():
            pins[key].add(_scope(item, ticket, legacy=True))
    executions = defaultdict(dict)
    excluded = []
    for raw in sw.get("executions") if isinstance(sw.get("executions"), list) else []:
        entry = _mapping(raw)
        ident, run = entry.get("ticket"), entry.get("run")
        if not _text(ident) or not _text(run):
            gaps.append("missing execution identity")
            continue
        if ident not in tickets:
            excluded.append(dict(ticket=ident, run=run, reason="unlinked"))
            continue
        ticket = tickets[ident]
        if (entry.get("revision") != revision or not _text(entry.get("scope")) or entry["scope"] not in pins[ident]
                or entry.get("test") != ticket["test"]):
            excluded.append(dict(ticket=ident, run=run, reason="different revision or scope"))
            continue
        state = entry.get("state")
        if (not _text(entry.get("evidence")) or entry.get("receipt") != digest(
                {k: v for k, v in entry.items() if k != "receipt"})
                or state not in ("ran", "error", "skipped") or (state == "ran" and "actual" not in entry)):
            gaps.append("incomplete execution for " + ident)
            continue
        if verified_executions is not None and entry["receipt"] not in verified_executions:
            excluded.append(dict(ticket=ident, run=run, reason="execution has no matching owner registration"))
            continue
        executions[ident].setdefault(run, {})[entry["receipt"]] = entry
    evaluated = 0
    for ident, ticket in tickets.items():
        runs, outcomes = executions[ident], set()
        for run, observations in runs.items():
            if len(observations) > 1:
                outcomes.add("CONFLICT")
            for row in observations.values():
                evidence.append(row)
                if row["state"] == "skipped":
                    excluded.append(dict(ticket=ident, run=run, reason="skipped"))
                elif row["state"] == "error":
                    outcomes.add("FAIL")
                else:
                    outcomes.add("PASS" if digest(row["actual"]) == digest(ticket["expected"]) else "FAIL")
        if not outcomes:
            gaps.append("no current execution for " + ident)
        else:
            evaluated += 1
        verdict = "CONFLICT" if len(outcomes) > 1 else next(iter(outcomes), "UNKNOWN")
        checks.append(dict(ticket=ident, caller=ticket["caller"], phase=ticket["phase"],
                           test=ticket["test"], expected=ticket["expected"], result=verdict,
                           runs=sorted(runs)))
    results = {c["result"] for c in checks}
    verdict = ("CONFLICT" if "CONFLICT" in results else "FAIL" if "FAIL" in results else
               "UNKNOWN" if gaps or not checks else "PASS")
    if item.get("discipline") != "software":
        verdict = "UNKNOWN"
    summary = flags.flags(verdict, gaps, [inventory], item.get("date"))
    return dict(**summary, affected=affected, evidence=evidence, checks=checks, gaps=gaps,
                revision=revision, inventory_source=inventory.get("evidence"),
                excluded=excluded, continuation=inventory.get("next"), remaining=inventory.get("remaining"),
                coverage=dict(affected=len(affected), tickets=len(tickets), evaluated=evaluated,
                              passed=sum(c["result"] == "PASS" for c in checks)),
                authority="NONE")

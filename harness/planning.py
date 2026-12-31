"""Build decision routes from supplied evidence and procedure contracts."""

from collections import deque
from copy import deepcopy
import json
from pathlib import Path

from .commands import slash
from .state import condition_text, digest, functional_context, require, text

VERSION = 1
COMMAND = slash("plan")
REQUIRED = "project request_id revision purpose decision intended_result stop_condition"
STAGE_TEXT = "id method output protocol approval_rule failure_action stop_condition"
ROUTE_TEXT = "id kind scope outcome rationale first_useful_output stop_condition"
KINDS = {
    "reuse",
    "concept_comparison",
    "local_check",
    "direct_detail",
    "records_check",
    "test_proposal",
    "procedure",
}


def identifiers(values):
    require(type(values) is list, "expected an array of identifiers")
    result = [text(value, strict=True) for value in values]
    require(len(set(result)) == len(result), "duplicate identifier")
    return result


def records(values):
    require(
        type(values) is list and all(type(value) is dict for value in values),
        "expected an array of records",
    )
    result = {}
    for value in values:
        key = text(value["id"], strict=True)
        require(key not in result, f"duplicate identifier {key}")
        result[key] = value
    return result


def positive(value):
    require(type(value) is int and value > 0, "expected a positive integer revision")
    return value


def prerequisite_order(entries, targets, missing, cycle):
    """Give each target and its prerequisites, prerequisites first, for a chain of any length.

    missing(ident, dependent) and cycle(ident) give the text of the error."""
    ordered, visiting, stack = {}, set(), []

    def enter(ident, dependent=None):
        require(ident in entries, missing(ident, dependent))
        require(ident not in visiting, cycle(ident))
        if ident in ordered:
            return False
        visiting.add(ident)
        stack.append((ident, iter(entries[ident]["prerequisites"])))
        return True

    for target in targets:
        enter(target)
        while stack:
            ident, previous = stack[-1]
            if not any(enter(name, ident) for name in previous):
                stack.pop()
                visiting.remove(ident)
                ordered[ident] = entries[ident]
    return ordered


def stage_graph(stages, targets):
    """Trace all dependencies from the requested outputs in dependency order."""
    return prerequisite_order(stages, targets, lambda ident, _: f"missing stage {ident}",
                              lambda ident: f"stage dependency cycle at {ident}")


def same_condition(first, second):
    """True when two condition values are equal, for example 20 and 20.0, or 5 kN and 5000 N."""
    from . import operations  # noqa: F401  the import puts the folder kb/ on the module path
    from units import equal_values

    return equal_values(first, second)


def purpose_applies(record, purpose, default):
    return record.get("purpose", default) == purpose or purpose in record.get(
        "supported_purposes", []
    )


def evidence_current(pin, request, scope, original_purpose):
    return (
        pin is not None
        and pin.get("applicable") is True
        and pin.get("artifact_revision", request["revision"]) == request["revision"]
        and pin.get("scope", scope) == scope
        and purpose_applies(pin, request["purpose"], original_purpose)
    )


COMPARISON_FIELDS = ("object", "paired_revision", "view", "units", "datum", "frame",
                     "feature", "comparison_scope", "intended_claim")


def comparison_identity(record):
    return {key: text(record[key]) for key in COMPARISON_FIELDS}


def stated_conditions(record):
    """The named conditions of a record. A value that is no object states none, and `unread_conditions` names it."""
    value = record.get("conditions")
    return value if isinstance(value, dict) else {}


def unread_conditions(rows):
    """Name each value of `conditions` that is no object. `rows` gives the source and its record."""
    return [dict(field="conditions", source=source, reason="no object with named conditions", value=record["conditions"])
            for source, record in rows if isinstance(record, dict) and record.get("conditions") is not None
            and not isinstance(record["conditions"], dict)]


def dependency_keys(pin):
    keys = set()
    if isinstance(pin.get("path"), str) and pin["path"]:
        keys.add(("path", pin["path"]))
    if all(key in pin for key in ("kb", "id", "revision")):
        keys.add(("source", pin["kb"], pin["id"], pin["revision"]))
    if pin.get("sha256"):
        keys.add(("artifact", pin["sha256"]))
    if pin.get("decision_id") is not None and pin.get("decision_revision") is not None:
        keys.add(("decision", pin["decision_id"], pin["decision_revision"]))
    if pin.get("input_name") is not None and pin.get("input_revision") is not None:
        keys.add(("input", pin["input_name"], pin["input_revision"]))
    if pin.get("stage_id") is not None:
        keys.add(("stage", pin["stage_id"]))
    return keys


def common_observations(route):
    """The route lists all observations, including those owned by individual stages."""
    assigned = {key for row in route.get("stages", ()) for key in row.get("required_observations", ())}
    return set(route.get("source_refs", ())) - assigned


def case_fields(request):
    """Return the digest of each field of a case, and of each named condition."""
    return {name: digest(value) for name, value in [
        *((name, value) for name, value in request.items() if name != "conditions" or not isinstance(value, dict)),
        *((f"conditions.{name}", value) for name, value in stated_conditions(request).items())]}


def changed_names(earlier, current):
    """Return the sorted names whose values differ in two records of digests."""
    return sorted(name for name in earlier.keys() | current.keys() if earlier.get(name) != current.get(name))


def stage_inputs(route, stage):
    """The input versions of a stage: its own, and each version of the route that no stage owns."""
    assigned = {name for row in route["stages"] for name in row.get("input_versions", {})}
    return {**{name: value for name, value in route.get("input_versions", {}).items() if name not in assigned},
            **stage.get("input_versions", {})}


def stage_basis(record, stage):
    """Return the digest of each part of a route record that decides one stage, by its name."""
    route, evidence = record["route"], record["evidence"]
    parts = {f"stage.{name}": value for name, value in stage.items() if name not in {"input_versions", "artifact_revision"}}
    parts.update({f"input.{name}": value for name, value in stage_inputs(route, stage).items()})
    parts.update({f"evidence.{name}": evidence.get(name)
                  for name in common_observations(route) | set(stage.get("required_observations", ()))})
    parts.update({name: route.get(name) for name in ("scope", "purpose", "artifact_revision")})
    parts["conditions"] = route.get("conditions") or {}
    return {name: digest(value) for name, value in parts.items()}


def route_changes(state, earlier, current):
    """Compare each stage of a route record with the current route of its family. An equal stage gives no change."""
    known = {row["id"]: row for row in current["route"]["stages"]}
    fields = [record.get("case_fields") for record in (earlier, current)]
    conditions = [] if None in fields else [name for name in changed_names(*fields) if name.startswith("conditions")]
    changes = []
    for stage in earlier["route"]["stages"]:
        change = dict(stage_id=stage["id"], observed_revision=current["route"]["revision"])
        if stage["id"] not in known:
            changes.append(dict(change, reason="stage absent from the current route revision"))
            continue
        parts = changed_names(stage_basis(earlier, stage), stage_basis(current, known[stage["id"]]))
        snapshot = state["stages"].get(state["active"].get(stage.get("operation")))
        if snapshot:
            named = snapshot["contract"].get("conditions") or {}
            parts += [name for name in conditions if name == "conditions" or name.partition(".")[2] in named]
        if parts:
            changes.append(dict(change, reason="stage differs in the current route revision", parts=parts))
        elif conditions and not snapshot:
            changes.append(dict(change, unknown=True, reason="no active procedure states which conditions this stage reads",
                                parts=conditions))
    return changes


def affected_stages(route, evidence, changes, impacts=()):
    """Follow explicit dependency pins and propagate affected coverage through the route."""
    changed = set().union(*(dependency_keys(pin) for pin in changes))
    incomplete = set().union(*(dependency_keys(pin) for pin in changes if pin.get("unknown")))
    causes = {}
    for pin in changes:
        cause = {key: pin[key] for key in (
            "kb", "kind", "id", "revision", "source_revision", "input_name",
            "input_revision", "observed_revision", "stage_id", "sha256", "path", "failure_code", "failed_operation",
            "reason", "root_changed", "impact_coverage", "resource_key",
            "method_revision", "observed_method", "case_fields", "parts",
        ) if key in pin}
        cause.setdefault("unknown", bool(pin.get("unknown")))
        for key in dependency_keys(pin):
            causes.setdefault(key, []).append(cause)
    edges = {}
    for impact in impacts:
        result = impact.get("result", impact)
        root = dependency_keys(result.get("root", {}))
        reached = set().union(*(dependency_keys(pin) for pin in result.get("dependents", ())))
        partial = result.get("outcome") != "complete" or result.get("page", {}).get("has_more")
        for key in root:
            edges.setdefault(key, []).append(reached)
            if partial:
                incomplete.add(key)
    # Propagate each stable root cause once per dependency. A cycle then reaches
    # a fixed point without duplicating causes or losing a later root.
    def cause_id(cause):
        return json.dumps(cause, sort_keys=True, separators=(",", ":"))

    pending = deque((key, cause) for key in sorted(causes, key=repr)
                    for cause in sorted(causes[key], key=cause_id))
    propagated = {(key, cause_id(cause)) for key, cause in pending}
    while pending:
        source, cause = pending.popleft()
        outgoing = edges.get(source, ())
        for reached in outgoing:
            for dependency in sorted(reached, key=repr):
                changed.add(dependency)
                marker = (dependency, cause_id(cause))
                if marker not in propagated:
                    propagated.add(marker)
                    causes.setdefault(dependency, []).append(cause)
                    pending.append((dependency, cause))
    # A shorter path can reach a consumer before a partial path reaches the
    # same node. Propagate uncertainty independently of cause deduplication.
    uncertain = deque(incomplete & changed)
    while uncertain:
        for reached in edges.get(uncertain.popleft(), ()):
            newly_uncertain = reached - incomplete
            incomplete.update(newly_uncertain)
            uncertain.extend(newly_uncertain)
    stages = {row["id"]: row for row in route["stages"]}
    ordered = stage_graph(stages, list(stages))
    route_pins = common_observations(route)
    assigned_inputs = {name for stage in stages.values() for name in stage.get("input_versions", {})}
    common_inputs = {name: revision for name, revision in route.get("input_versions", {}).items()
                     if name not in assigned_inputs}
    affected = {}
    for key, stage in ordered.items():
        names = route_pins | set(stage["required_observations"])
        pins = set().union(*(dependency_keys(evidence[name]) for name in names if name in evidence))
        inputs = dict(common_inputs, **stage.get("input_versions", {}))
        pins.update(("input", name, revision) for name, revision in inputs.items())
        pins.add(("stage", key))
        predecessors = [affected[name] for name in stage["prerequisites"] if name in affected]
        direct = pins & changed
        if direct or predecessors:
            root_causes = []
            for dependency in sorted(direct, key=repr):
                root_causes.extend(causes.get(dependency, ()))
            for previous in predecessors:
                root_causes.extend(previous["causes"])
            # Stable de-duplication preserves source root order and prevents path expansion.
            unique_causes = []
            seen_causes = set()
            for cause in root_causes:
                marker = json.dumps(cause, sort_keys=True, separators=(",", ":"))
                if marker not in seen_causes:
                    seen_causes.add(marker)
                    unique_causes.append(cause)
            unique_causes.sort(key=lambda cause: json.dumps(cause, sort_keys=True, separators=(",", ":")))
            unknown = (bool(pins & incomplete)
                       or any(row["status"] == "UNKNOWN" for row in predecessors))
            affected[key] = dict(
                stage=key,
                status="UNKNOWN" if unknown else "REOPEN",
                reason="recorded impact coverage incomplete" if unknown else "pinned dependency changed",
                causes=unique_causes,
                predecessors=[row["stage"] for row in predecessors],
            )
    return list(affected.values())


def stage_record(raw, request):
    stage = dict(raw)
    for field in STAGE_TEXT.split():
        text(stage[field])
    for field in ("prerequisites", "required_observations", "reviewer_roles"):
        stage[field] = identifiers(stage.get(field, []))
    require(
        stage.get("artifact_revision", request["revision"]) == request["revision"],
        f"stage {stage['id']} uses an incompatible artifact revision",
    )
    stage["artifact_revision"] = request["revision"]
    if "write" in stage:
        from .registry import relative
        from .operations import sha256

        write = stage["write"]
        require(type(write) is dict and "path" in write
                and not write.keys() - {"path", "previous_digest", "output_digest"},
                "invalid stage write scope")
        relative(write["path"], "stage output", (".json",))
        for key in ("previous_digest", "output_digest"):
            if write.get(key) is not None:
                sha256(write[key])
    return stage


def bind_versions(known, incoming):
    for name, revision in incoming.items():
        text(name)
        text(revision)
        require(
            known.get(name, revision) == revision, f"incompatible revision for {name}"
        )
        known[name] = revision


def require_review(stages, targets, route, request):
    policy = request.get("review")
    if route["outcome"] != request["intended_result"] or not policy:
        return targets
    ident = text(policy["id"], strict=True)
    roles = identifiers(policy["reviewer_roles"])
    require(roles, "review requires named reviewer roles")
    existing = stages.get(ident)
    prerequisites = existing["prerequisites"] if existing else targets[-1:]
    review = stage_record(
        dict(
            id=ident,
            method=policy["method"],
            prerequisites=prerequisites,
            output=route["outcome"],
            protocol=policy["protocol"],
            reviewer_roles=roles,
            approval_rule=policy["approval_rule"],
            failure_action=policy["failure_action"],
            stop_condition=request["stop_condition"],
            required_observations=policy.get("required_observations", []),
        ),
        request,
    )
    if existing is not None:
        require(
            targets[-1] == ident
            and all(existing[key] == value for key, value in review.items())
            and any(stages[key]["output"] == route["outcome"] for key in prerequisites),
            "route review does not satisfy the requested review policy",
        )
        return targets
    stages[ident] = review
    return [*targets[:-1], ident]


def require_route(route, request):
    """Check the statements of a route that concern each of its stages."""
    for field in ROUTE_TEXT.split():
        text(route[field])
    require(route["kind"] in KINDS, f"unknown route kind {route['kind']}")
    require(
        route["stop_condition"] == request["stop_condition"]
        or route["kind"] == "test_proposal",
        "route has a different stopping condition",
    )
    require(
        route["outcome"] == request["intended_result"]
        or route["kind"] == "test_proposal",
        "route does not deliver the intended result",
    )
    require(
        route["kind"] != "test_proposal"
        or route["outcome"] != request["intended_result"],
        "a test proposal must declare its separate outcome",
    )
    require(
        route.get("artifact_revision", request["revision"]) == request["revision"],
        "route uses an incompatible artifact revision",
    )
    require(
        route.get("purpose", request["purpose"]) == request["purpose"],
        "route serves a different purpose",
    )
    require(route.get("applicable", True) is True, "procedure is inapplicable")
    if request.get("required_route_kind"):
        require(
            route["kind"] == request["required_route_kind"],
            "route uses a different method",
        )
    expected = stated_conditions(request)
    require(
        all(
            same_condition(expected.get(key), value)
            for key, value in stated_conditions(route).items()
        ),
        "route operating conditions differ",
    )


def route_record(raw, request, evidence, common, mandatory, *, original_purpose=None,
                 store=None, state=None):
    route = dict(raw)
    if original_purpose is None:
        original_purpose = request["purpose"]
    require_route(route, request)
    own = records(route["stages"])
    require(not own.keys() & common.keys(), "route replaces a shared stage")
    stages = {
        key: stage_record(value, request) for key, value in (common | own).items()
    }
    targets = identifiers(route["targets"])
    require(targets, "route needs a target stage")
    require(
        stages.get(targets[-1], {}).get("output") == route["outcome"],
        "target stage output differs from route outcome",
    )
    stage_graph(stages, own)
    original_target = targets[-1]
    targets = require_review(stages, targets, route, request)
    traced = stage_graph(stages, targets)
    primary = stage_graph(stages, targets[-1:])
    required = mandatory if route["kind"] != "test_proposal" else set()
    require(
        required <= primary.keys(),
        "route omits mandatory stages: " + ", ".join(sorted(required - primary.keys())),
    )
    if request.get("required_method"):
        require(
            any(
                stage["method"] == request["required_method"]
                for stage in traced.values()
            ),
            "route omits the requested method",
        )
    versions = dict(route.get("input_versions", {}))
    for stage in traced.values():
        require(
            purpose_applies(stage, request["purpose"], request["purpose"]),
            f"stage {stage['id']} serves a different purpose",
        )
        bind_versions(versions, stage.get("input_versions", {}))
    current = request.get("input_versions", {})
    require(
        all(current.get(pin, version) == version for pin, version in versions.items()),
        "route has stale input revisions",
    )
    order = route.get("order")
    if order is not None:
        order = identifiers(order)
        if targets[-1] != original_target and targets[-1] not in order:
            order.append(targets[-1])
        require(
            set(order) == traced.keys(), "stage order must include the complete route"
        )
        preceding = set()
        for key in order:
            require(
                set(traced[key]["prerequisites"]) <= preceding,
                f"stage {key} must follow its prerequisites",
            )
            preceding.add(key)
        traced = {key: traced[key] for key in order}
    capability_stages = [stage for stage in traced.values() if "capability" in stage]
    if capability_stages:
        from . import capabilities

        entries = capabilities.load()
        for stage in capability_stages:
            try:
                binding = capabilities.plan_reference(stage["capability"], stage, evidence, store=store,
                                                      state=state, entries=entries)
            except (ValueError, KeyError, TypeError, OSError) as error:
                raise ValueError(f"stage {stage['id']}: {error}") from error
            stage["required_observations"] = list(dict.fromkeys([
                *stage["required_observations"], *(pin["id"] for pin in binding["evidence"].values()),
            ]))
    pins = sorted(
        set(identifiers(route.get("source_refs", [])))
        | {pin for stage in traced.values() for pin in stage["required_observations"]}
    )
    missing = [
        key
        for key in pins
        if not evidence_current(
            evidence.get(key), request, route["scope"], original_purpose
        )
    ]
    require(not missing, "missing or inapplicable evidence: " + ", ".join(missing))
    cost = route.get("cost")
    if cost is not None:
        require(
            type(cost) is dict
            and type(cost["amount"]) in (int, float)
            and 0 <= cost["amount"] < float("inf"),
            "invalid cost amount",
        )
        for field in ("unit", "basis", "source"):
            text(cost[field])
        require(cost["source"] in pins, "cost needs an applicable source reference")
        cost_source = evidence[cost["source"]]
        require(
            purpose_applies(cost, request["purpose"], original_purpose)
            and cost_source.get("basis", cost["basis"]) == cost["basis"],
            "cost basis does not apply to the requested purpose",
        )
    route.update(
        targets=targets,
        revision=positive(route.get("revision", 1)),
        artifact_revision=request["revision"],
        purpose=request["purpose"],
        source_refs=pins,
        input_versions=versions,
        declared_omissions=identifiers(route.get("declared_omissions", [])),
        stages=list(traced.values()),
        cost=cost,
        uncertainty=route.get("uncertainty"),
        rework_risk=route.get("rework_risk"),
    )
    route["digest"] = digest(route)
    return route


def revise(edit, available, raw_routes, request, evidence, common, mandatory, *, store=None, state=None):
    key = text(edit["route_id"], strict=True)
    original = available[key]
    require(original["revision"] == edit["previous_revision"], "stale route revision")
    require(
        not edit.keys()
        - {"route_id", "previous_revision", "merge", "omit", "order", "purpose"},
        "unknown route edit field",
    )
    parent = deepcopy(raw_routes[key])
    parent["revision"] = original["revision"] + 1
    stages = records(parent["stages"])
    for other in identifiers(edit.get("merge", [])):
        require(other != key, "cannot merge a route with itself")
        require(other in available, f"merge route {other} is unavailable")
        candidate = available[other]
        versions = dict(parent.get("input_versions", {}))
        bind_versions(versions, candidate["input_versions"])
        parent["input_versions"] = versions
        for field in (
            "scope",
            "outcome",
            "artifact_revision",
            "purpose",
            "stop_condition",
        ):
            require(
                original[field] == candidate[field], f"merge has incompatible {field}"
            )
        for ident, stage in records(raw_routes[other]["stages"]).items():
            require(
                ident not in stages or stages[ident] == stage,
                f"merge has incompatible stage {ident}",
            )
            stages[ident] = stage
        parent["targets"] = list(
            dict.fromkeys([*parent["targets"], *raw_routes[other]["targets"]])
        )
        for field in ("source_refs", "declared_omissions"):
            parent[field] = sorted(set(parent.get(field, [])) | set(candidate[field]))
        parent["cost"] = None
    omitted = identifiers(edit.get("omit", []))
    for ident in omitted:
        require(
            ident in stages and ident not in mandatory, f"cannot omit stage {ident}"
        )
        require(ident != parent["targets"][-1], f"cannot omit outcome stage {ident}")
        del stages[ident]
    parent["targets"] = [ident for ident in parent["targets"] if ident not in omitted]
    if "order" in parent:
        parent["order"] = [ident for ident in parent["order"] if ident not in omitted]
    parent["declared_omissions"] = sorted(
        set(parent.get("declared_omissions", [])) | set(omitted)
    )
    parent["stages"] = list(stages.values())
    if "order" in edit:
        parent["order"] = edit["order"]
    original_purpose = request["purpose"]
    if "purpose" in edit:
        purpose = text(edit["purpose"])
        require(
            purpose == request["purpose"]
            or all(
                purpose in raw_routes[name].get("supported_purposes", [])
                for name in [key, *edit.get("merge", [])]
            ),
            "source procedures do not establish applicability for the changed purpose",
        )
        request = dict(request, purpose=purpose)
        parent["purpose"] = purpose
    return route_record(
        parent, request, evidence, common, mandatory, original_purpose=original_purpose,
        store=store, state=state,
    )


def procedure_stage(ident, procedure, request):
    """Return the stage of a procedure and each cause that makes it unavailable. The evidence has its own check."""
    causes = []
    refs = identifiers(procedure.get("source_refs", []))
    if not refs:
        causes.append("Procedure needs an applicable source reference.")
    if not purpose_applies(procedure, request["purpose"], request["purpose"]):
        causes.append(f"Procedure purpose differs: {procedure['purpose']}")
    declared = dict(stated_conditions(procedure))
    declared.update({key: procedure[key] for key in ("function", "occurrence", "interface")
                     if key in procedure})
    supplied = {**request.get("conditions", {}), **{key: request[key] for key in declared if key in request}}
    mismatched = [key for key, value in declared.items() if key in supplied and not same_condition(value, supplied[key])]
    missing = [key for key in declared if key not in supplied]
    # A procedure with declared occurrence/interface scope must also state
    # each requested functional field. A truly generic procedure has no
    # declared context and remains eligible for independent tasks.
    if declared:
        missing.extend(key for key in ("function", "occurrence", "interface")
                       if key in supplied and key not in declared)
    missing = list(dict.fromkeys(missing))
    if mismatched or missing:
        details = []
        if mismatched:
            details.append("different " + ", ".join(sorted(set(mismatched))))
        if missing:
            details.append("missing " + ", ".join(missing))
        causes.append("Procedure context " + " and ".join(details))
    try:
        row = dict(procedure, method=procedure.get("method", procedure.get("title", ident)))
        row["required_observations"] = list(dict.fromkeys([*refs, *procedure.get("required_observations", [])]))
        return stage_record(row, request), causes
    except (ValueError, KeyError, TypeError) as error:
        return None, [*causes, error]


def procedure_route(ident, procedure, stage_list, request):
    """Return the route that delivers the output of one procedure."""
    return dict(
        id=ident,
        kind=procedure.get("route_kind", "procedure"),
        scope=text(procedure["scope"]),
        outcome=stage_list[-1]["output"],
        rationale=procedure.get(
            "rationale", f"Use the {stage_list[-1]['method']} procedure."
        ),
        first_useful_output=stage_list[0]["output"],
        stop_condition=procedure.get(
            "route_stop_condition", request["stop_condition"]
        ),
        stages=stage_list,
        targets=[ident],
        uncertainty=procedure.get("uncertainty"),
        rework_risk=procedure.get("rework_risk"),
        cost=procedure.get("cost"),
        conditions=procedure.get("conditions", {}),
        declared_omissions=procedure.get("declared_omissions", []),
    )


def procedure_routes(request, evidence):
    """Trace project procedure contracts backwards from each available deliverable.

    Return the routes, the unavailable procedures, and each procedure with its stage and its causes."""
    procedures = records(request.get("procedures", []))
    for ident, pin in evidence.items():
        if "procedure" in pin:
            procedure = dict(pin["procedure"])
            key = text(procedure.setdefault("id", ident), strict=True)
            require(key not in procedures, f"duplicate procedure {key}")
            procedure["source_refs"] = list(
                dict.fromkeys([ident, *procedure.get("source_refs", [])])
            )
            procedures[key] = procedure

    stages, unavailable, checked = {}, [], {}
    for ident, procedure in procedures.items():
        stage, causes = procedure_stage(ident, procedure, request)
        checked[ident] = procedure, stage, causes
        if causes:
            unavailable.append(dict(id=ident, prerequisite=str(causes[0])))
        else:
            stages[ident] = stage

    routes = []
    for ident, stage in stages.items():
        procedure = procedures[ident]
        kind = procedure.get("route_kind", "procedure")
        outcome = stage["output"]
        final = outcome == request["intended_result"]
        if not final and kind != "test_proposal":
            continue
        try:
            trace = stage_graph(stages, [ident])
            for step in trace.values():
                source = procedures[step["id"]]
                require(
                    source["scope"] == procedure["scope"],
                    f"procedure {step['id']} serves a different scope",
                )
                require(
                    source.get("applicable", True) is True,
                    f"procedure {step['id']} is inapplicable",
                )
                require(
                    all(
                        same_condition(request.get("conditions", {}).get(key), value)
                        for key, value in stated_conditions(source).items()
                    ),
                    f"procedure {step['id']} uses different operating conditions",
                )
            routes.append(procedure_route(ident, procedure, list(trace.values()), request))
        except (ValueError, KeyError, TypeError) as error:
            unavailable.append(dict(id=ident, prerequisite=str(error)))
    return routes, unavailable, checked


def cause_text(cause):
    return f"missing field {cause.args[0]}" if isinstance(cause, KeyError) else str(cause)


def partial_chain(ident, outcome, target, stages, check, mandatory=()):
    """Separate a chain into its usable, open and waiting stages, or return None without a usable or an open stage.

    `stages` maps an ID to an object with `prerequisites`. check(ID) gives the causes that make a stage unavailable.
    """
    known, reached = {}, [target]
    for key in reached:
        known[key] = dict(prerequisites=identifiers(stages.get(key, {}).get("prerequisites", [])))
        reached.extend(name for name in known[key]["prerequisites"] if name not in reached)
    chain, own, usable = stage_graph(known, [target]), {}, []
    for key, stage in chain.items():
        try:
            own[key] = check(key) if key in stages else [f"missing stage {key}"]
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            own[key] = [error]
        if not own[key] and all(name in usable for name in stage["prerequisites"]):
            usable.append(key)
    stopped = [dict(id=key, reason=". ".join(map(cause_text, causes))) for key, causes in own.items() if causes]
    stopped += [dict(id=key, reason="the chain omits this mandatory stage") for key in sorted(set(mandatory) - chain.keys())]
    if not usable or not stopped:
        return None
    return dict(id=ident, outcome=outcome, usable=usable, open=stopped,
                waiting=[key for key in chain if not own[key] and key not in usable])


def partial_routes(request, evidence, procedures, routes, common, mandatory, *, store=None, state=None):
    """Return the usable part of each chain for the intended result. It authorizes no stage."""
    purpose, wanted, result = request["purpose"], request["intended_result"], []
    # The planner adds the review stage to a complete route.
    mandatory = mandatory - {(request.get("review") or {}).get("id")}

    def missing_pins(names, scope):
        missing = [name for name in sorted(names) if not evidence_current(evidence.get(name), request, scope, purpose)]
        return ["missing or inapplicable evidence: " + ", ".join(missing)] if missing else []

    def stage_causes(stage, scope):
        causes = missing_pins(stage["required_observations"], scope)
        stale = sorted(name for name, revision in stage.get("input_versions", {}).items()
                       if request.get("input_versions", {}).get(name) != revision)
        if stale:
            causes.append("stale input revisions: " + ", ".join(stale))
        if "capability" in stage:
            from . import capabilities

            try:
                capabilities.plan_reference(stage["capability"], stage, evidence, store=store, state=state,
                                            entries=capabilities.load())
            except (ValueError, KeyError, TypeError, OSError) as error:
                causes.append(error)
        return causes

    def procedure_causes(key, scope):
        procedure, stage, causes = procedures[key]
        causes = [*causes, *(stage_causes(stage, scope) if stage else ())]
        if procedure.get("scope") != scope:
            causes.append(f"procedure {key} serves a different scope")
        if procedure.get("applicable", True) is not True:
            causes.append(f"procedure {key} is inapplicable")
        return causes

    def route_causes(raw, scope):
        causes = [] if purpose_applies(raw, purpose, purpose) else [f"stage {raw['id']} serves a different purpose"]
        return causes + stage_causes(stage_record(raw, request), scope)

    def of_procedure(ident):
        procedure = procedures[ident][0]
        scope = text(procedure["scope"])
        end = dict(output=wanted, method=ident)
        # The conditions of a procedure are a check of its own stage.
        require_route(dict(procedure_route(ident, procedure, [end], request), conditions={}), request)
        return partial_chain(ident, wanted, ident, {key: row[0] for key, row in procedures.items()},
                             lambda key: procedure_causes(key, scope), mandatory)

    def of_route(ident):
        route = routes[ident]
        require_route(route, request)
        scope, own = route["scope"], records(route["stages"])
        require(not own.keys() & common.keys(), "route replaces a shared stage")
        require(not missing_pins(identifiers(route.get("source_refs", [])), scope), "missing or inapplicable evidence")
        stages = common | own
        return partial_chain(ident, wanted, identifiers(route["targets"])[-1], stages,
                             lambda key: route_causes(stages[key], scope), mandatory)

    chains = [(of_procedure, ident) for ident, row in procedures.items() if row[0].get("output") == wanted and ident not in routes]
    chains += [(of_route, ident) for ident, route in routes.items() if route.get("outcome") == wanted]
    for chain, ident in chains:
        try:
            result.append(chain(ident))
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            pass  # A cause concerns the complete chain. `unavailable` names it.
    return [row for row in result if row]


def criterion_records(values):
    """Accept a criterion as a string or as a record with an id. The name lower_cost states a goal and the direction lower."""
    require(type(values) is list, "expected an array of criteria")
    rows = [dict(id=text(value, strict=True)) if isinstance(value, str) else dict(value) for value in values]
    for row in records(rows).values():
        if row["id"] == "lower_cost":
            row["direction"] = "lower"
            row.setdefault("kind", "goal")
    return rows


def weigh_routes(request, routes, comparable_cost):
    """Weigh the routes of one outcome with the supplied claims and the cost records."""
    from .decisions import weigh

    ids = {row["id"] for row in routes}
    claims = [row for row in request.get("claims", []) if row.get("option_id") in ids]
    if comparable_cost:
        claims += [dict(id=f"cost of {row['id']}", option_id=row["id"], criterion_id="lower_cost", side="for",
                        value=row["cost"]["amount"], evidence_id=row["cost"]["source"],
                        text=f"{row['cost']['amount']} {row['cost']['unit']}") for row in routes]
    return weigh(dict(options=[dict(id=row["id"], statement=row["rationale"]) for row in routes],
                      criteria=criterion_records(request.get("criteria", [])), claims=claims))


def compare(request, alternatives, unavailable=()):
    groups = {}
    for route in alternatives:
        key = (route["purpose"], route["scope"], route["outcome"])
        groups.setdefault(key, []).append(route)
    comparisons = []
    for (purpose, scope, outcome), routes in groups.items():
        bases = {
            (row["cost"]["unit"], row["cost"]["basis"]) for row in routes if row["cost"]
        }
        comparable_cost = len(bases) == 1 and all(
            row["cost"] is not None for row in routes
        )
        comparisons.append(
            dict(
                decision=request["decision"],
                purpose=purpose,
                scope=scope,
                outcome=outcome,
                alternatives=[row["id"] for row in routes],
                comparable_cost=comparable_cost,
            )
        )
    applicable = [row for row in alternatives if row["purpose"] == request["purpose"]]
    primary = [
        row for row in applicable if row["outcome"] == request["intended_result"]
    ]
    primary_groups = [
        group
        for group in comparisons
        if group["purpose"] == request["purpose"]
        and group["outcome"] == request["intended_result"]
    ]
    selected, weighed = None, None
    open_reason = "Project decision or comparable evidence required."
    if len(primary) == 1 or (not primary and len(applicable) == 1):
        selected = (primary or applicable)[0]
        reason = "Only one applicable route for this outcome."
        blocked = [row["id"] for row in unavailable if row["id"] != selected["id"]]
        if blocked:
            reason += f" Its merit was not compared. Other routes lack a prerequisite: {', '.join(blocked)}."
        condition = (
            "Another procedure supplies the same outcome with applicable evidence."
        )
        if not primary:
            reason = (
                "No applicable route reaches the intended result. "
                f"This route supplies a separate outcome: {selected['outcome']}."
            )
            condition = "A procedure supplies the intended result with applicable evidence."
        if any(c.get("option_id") == selected["id"] for c in request.get("claims", [])):
            weighed = weigh_routes(request, [selected], False)
            if not weighed["recommendation"]["option_id"]:
                open_reason = weighed["recommendation"]["reason"]
                selected = None
    elif len(primary) > 1 and len(primary_groups) == 1 and request.get("criteria"):
        names = [row["id"] for row in criterion_records(request["criteria"])]
        weighed = weigh_routes(request, primary, primary_groups[0]["comparable_cost"] and "lower_cost" in names)
        chosen = weighed["recommendation"]
        selected = next((row for row in primary if row["id"] == chosen["option_id"]), None)
        if selected and names == ["lower_cost"]:
            reason = "Lowest cost on the project's comparison basis."
            condition = "A cost observation or the comparison basis changes."
        elif selected:
            reason, condition = chosen["reason"], chosen["change_condition"]
        elif names != ["lower_cost"]:
            open_reason += " " + chosen["reason"]
    recommendation = (
        dict(route_id=selected["id"], reason=reason, change_condition=condition)
        if selected
        else dict(
            route_id=None, reason=open_reason
        )
    )
    if weighed and request.get("claims"):
        recommendation["weighing"] = weighed
    return comparisons, recommendation


def plan(request, *, store=None, state=None):
    """Return a versioned proposal from the request. Perform no downstream work."""
    require(
        type(request) is dict
        and type(request.get("version")) is int
        and request["version"] == VERSION,
        "expected planning request version 1",
    )
    for field in REQUIRED.split():
        require(field in request, f"missing {field}")
        text(request[field])
    request = deepcopy(request)
    criteria = [row["id"] for row in criterion_records(request.get("criteria", []))]
    evidence = records(request.get("evidence", []))
    for ident, claim in records(request.get("claims", [])).items():
        require(claim.get("evidence_id") in evidence and evidence[claim["evidence_id"]].get("applicable") is True,
                f"claim {ident} needs applicable evidence")
    for pin in evidence.values():
        require(
            type(pin.get("revision")) in (str, int) or pin.get("sha256"),
            f"evidence {pin['id']} requires a revision or digest",
        )
    common = records(request.get("shared_stages", []))
    mandatory = set(identifiers(request.get("mandatory_stages", [])))
    raw = records(request.get("routes", []))
    context_sources = []
    unread = unread_conditions([
        ("request", request), *((f"routes.{ident}", row) for ident, row in raw.items()),
        *((f"procedures.{ident}", row) for ident, row in records(request.get("procedures", [])).items()),
        *((f"evidence.{ident}", pin) for ident, pin in evidence.items()),
        *((f"evidence.{ident}.procedure", pin.get("procedure")) for ident, pin in evidence.items())])
    requested_context = {**stated_conditions(request),
                         **{key: request[key] for key in ("function", "occurrence", "interface")
                            if key in request}}
    required_conditions, differing = set(), []
    for ident, pin in evidence.items():
        # Conditions only describe the current planning request when their pin
        # applies to its revision, purpose, scope and explicit occurrence.
        if pin.get("applicable", True) is not True:
            continue
        if pin.get("artifact_revision", request["revision"]) != request["revision"]:
            continue
        if not purpose_applies(pin, request["purpose"], request["purpose"]):
            continue
        if request.get("scope") is not None and pin.get("scope", request["scope"]) != request["scope"]:
            continue
        declared = pin.get("conditions", {}) if isinstance(pin.get("conditions"), dict) else {}
        procedure = pin.get("procedure", {}) if isinstance(pin.get("procedure"), dict) else {}
        if isinstance(procedure.get("conditions"), dict):
            # A procedure states prerequisites; it does not establish facts about
            # the current object or occurrence.
            declared = {**declared, **procedure["conditions"]}
        declared = {**declared, **{key: pin[key] for key in ("function", "occurrence", "interface")
                                   if key in pin}}
        other = [dict(field=key, value=value, source=f"evidence.{ident}") for key, value in declared.items()
                 if key in requested_context and not same_condition(requested_context[key], value)]
        if other:
            # A record of another object says nothing about this one. A record of this object at another condition does.
            if not {row["field"] for row in other} & {"function", "occurrence", "interface"}:
                differing += other
            continue
        if any(key not in requested_context for key in ("occurrence",) if key in declared):
            continue
        if isinstance(procedure.get("conditions"), dict):
            required_conditions.update(procedure["conditions"])
        context_sources.append((f"evidence.{ident}", {"conditions": pin.get("conditions", {})}))
    functional = functional_context({"conditions": requested_context, "input": {}},
                                    context_sources, required_conditions, differing)
    if unread:
        functional["unread"] = [*functional.get("unread", ()), *unread]
    request["conditions"] = {**requested_context, **functional["conditions"]}
    generated, unavailable, procedures = procedure_routes(request, evidence)
    supplied = dict(raw)
    for proposal in generated:
        if raw.setdefault(proposal["id"], proposal) is not proposal:
            unavailable.append(dict(id=proposal["id"], prerequisite=(
                "an ID of its own. A supplied route has the ID of this procedure, and the plan shows the supplied route")))
    available = {}
    for key, candidate in raw.items():
        try:
            available[key] = route_record(
                candidate, request, evidence, common, mandatory, store=store, state=state,
            )
        except (ValueError, KeyError, TypeError) as error:
            unavailable.append(dict(id=key, prerequisite=str(error)))
    conflict = None
    prior_route = None
    if "edit" in request:
        try:
            revised = revise(
                request["edit"], available, raw, request, evidence, common, mandatory, store=store, state=state
            )
            prior_route = available[revised["id"]]
            available[revised["id"]] = revised
        except (ValueError, KeyError, TypeError) as error:
            conflict = str(error)
    alternatives, seen = [], {}
    for route in available.values():
        key = digest(
            {
                k: route[k]
                for k in (
                    "scope",
                    "outcome",
                    "stages",
                    "source_refs",
                    "stop_condition",
                    "declared_omissions",
                    "cost",
                    "uncertainty",
                    "rework_risk",
                    "purpose",
                )
            }
        )
        if key in seen and route["id"] != request.get("edit", {}).get("route_id"):
            unavailable.append(dict(id=route["id"], prerequisite=(
                f"a stage, source or cost that differs from route {seen[key]}. The two routes are equal")))
            continue
        seen.setdefault(key, route["id"])
        alternatives.append(route)
    groups, recommendation = compare(request, alternatives, unavailable)
    if functional["competing"]:
        # The plan keeps each possible result and names the difference beside it.
        recommendation = dict(recommendation, reason=recommendation["reason"] + "".join(
            f" The values of {name} differ: " + ", ".join(f"{condition_text(row['value'])} ({row['source']})" for row in rows) + "."
            for name, rows in functional["competing"].items()))
    proposal = (
        None
        if alternatives
        else dict(
            status="proposal",
            method=request.get(
                "proposed_method",
                "Establish the missing observations and review a method for the requested decision.",
            ),
            stop_condition=request["stop_condition"],
        )
    )
    result = dict(
        version=VERSION,
        request=request,
        functional_context=functional,
        alternatives=alternatives,
        comparison_groups=groups,
        criteria=criteria,
        recommendation=recommendation,
        unavailable=unavailable,
        revision_conflict=conflict,
        prior_route=prior_route,
        proposed_method=proposal,
        control=dict(action=("review the proposed routes and record a choice with eng_sk decide"
                             if alternatives and not conflict else "resolve the planning gap before choosing a route"),
                     **({"command": "eng_sk decide"} if alternatives and not conflict else {}),
                     scope=[dict(route_id=row["id"], scope=row["scope"],
                                 stages=[stage["id"] for stage in row["stages"]]) for row in alternatives],
                     reason="A planning proposal does not authorize execution."),
        source_guidance=[
            dict(
                id="R-SEH-NTRS-DECISION-CRITERIA",
                revision=1,
                snapshot="nasa-sections-02",
                scope="Decision criteria guidance",
                locator="§6.8.1.2.1, p. 197",
            )
        ],
    )
    if "architect" in request.get("roles", []):
        result["source_guidance"].append(
            dict(
                id="R-ARCH-WBDG-HANDOFF",
                revision=1,
                snapshot="building-program-01",
                scope="Building program release for design",
            )
        )
    if all(route["outcome"] != request["intended_result"] for route in alternatives):
        partial = partial_routes(request, evidence, procedures, supplied, common, mandatory, store=store, state=state)
        if partial:
            result["partial"] = partial
    if "handoff_scope" in request:
        from .handoffs import affected_plan

        result["handoff"] = affected_plan(store, request, alternatives)
    return dict(result, digest=digest(result))


def case_request(project, value):
    """Load a portable project case reference or accept an inline request."""
    if type(value) is dict and value.keys() == {"case"}:
        value = value["case"]
    if type(value) is str:
        relative = Path(text(value, strict=True))
        path = (project / relative).resolve()
        require(
            not relative.is_absolute()
            and path.is_relative_to(project)
            and path.suffix == ".json"
            and path.is_file(),
            "invalid project case reference",
        )
        return json.loads(path.read_bytes())
    return value


def prompt_argument(prompt):
    """Return the exact planning command's argument. Other text stays in normal routing."""
    from .commands import parse, recognized_family

    if recognized_family(prompt) != "plan":
        return None
    parts = prompt.split(maxsplit=1)
    require(len(parts) == 2, "supply a planning request or project case reference")
    argument = parts[1]
    if argument.startswith("{"):
        return json.loads(argument)
    return parse(prompt).argument

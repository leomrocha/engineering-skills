"""Discover and resolve existing engineering capabilities without invoking them."""

import json
from pathlib import Path
import re

from . import components, policy, registry
from .planning import prerequisite_order
from .state import digest, require, text, unique_object


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts/capabilities.json"
IDENTIFIER = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
ROUTED_COMPONENTS = (components.ROUTER, components.KNOWLEDGE_SEARCH,
                     "engineering-writing", "engineering-controlled-language")
CAD_COMPONENTS = (components.ROUTER, components.CAD_OWNER)

# Each source operation declares its actual access, evidence and artifact contract.
ENTRY_POINTS = {
    # Entry point: (implementation, operation, access, components, evidence, inputs, outputs).
    "eng_sk control /eng_sk_status":
        ("harness/cli.py", "status", "read-only", (), (), ("project-state",), ("status-record",)),
    "eng_sk control /eng_sk_skills list":
        ("harness/cli.py", "inventory", "read-only", (), (), ("project-state",), ("component-inventory",)),
    "catalog search_kbs":
        ("kb/mcp_catalog.py", "search", "read-only", (components.KNOWLEDGE_SEARCH,), ("source-scope",),
         ("catalog-query",), ("catalog-results", "resource-reference")),
    "catalog impact":
        ("kb/mcp_catalog.py", "dependency-expansion", "read-only", (components.KNOWLEDGE_SEARCH,), ("resource-pin",),
         ("resource-reference",), ("dependency-graph",)),
    "catalog exact record":
        ("kb/mcp_catalog.py", "record-read", "read-only", (components.KNOWLEDGE_SEARCH,), ("resource-pin",),
         ("resource-reference",), ("catalog-record",)),
    "catalog meanings":
        ("kb/mcp_catalog.py", "meaning-read", "read-only", (components.KNOWLEDGE_SEARCH,), ("vocabulary-revision",),
         ("meaning-query",), ("catalog-meaning",)),
    "eng_sk evaluate":
        ("harness/cli.py", "compatibility", "read-only", ROUTED_COMPONENTS, ("resource-pin",),
         ("resource-reference", "observations"), ("compatibility-result",)),
    "project CAD reader ifc-section":
        ("harness/procedure.py", "cad-ifc-section", "project-runner", CAD_COMPONENTS, ("model-pin",),
         ("ifc-model",), ("section-geometry",)),
    "eng_sk execute cad-projection":
        ("harness/procedure.py", "cad-projection", "trusted-control", (*ROUTED_COMPONENTS, components.CAD_OWNER), ("model-pin",),
         ("cad-geometry",), ("projection-result",)),
    "project CAD reader fit":
        ("harness/procedure.py", "cad-fit", "project-runner", (*CAD_COMPONENTS, "feature-tolerances"),
         ("model-pin", "feature-limit"),
         ("cad-geometry", "feature-limits"), ("fit-result",)),
    "eng_sk prepare":
        ("harness/registry.py", "prepare", "trusted-control", (components.ROUTER,), ("procedure-pin",),
         ("operation-request",), ("preparation-receipt",)),
    "eng_sk plan":
        ("harness/planning.py", "plan", "read-only", (*ROUTED_COMPONENTS, "engineering-discussion"), ("planning-input",),
         ("planning-case",), ("planning-proposal",)),
    "eng_sk report":
        ("harness/reporting.py", "report", "read-only", (*ROUTED_COMPONENTS, "engineering-format"), ("report-records",),
         ("report-request", "evidence-records"), ("engineering-report",)),
    "repository part-end":
        ("scripts/part_end.py", "part-end", "trusted-control", (components.ROUTER,), ("part-specification",),
         ("part-specification", "test-commands"), ("part-end-receipt",)),
}
OWNER_FREE = {"status", "inventory"}
ENTRY_FIELDS = {
    "id", "revision", "operation", "trigger", "constraints", "owner_profile", "inputs",
    "outputs", "components", "evidence", "prerequisites", "entry_point", "checks",
    "invalidation_keys",
}
INTERFACE_FIELDS = ("type", "object", "version", "units", "view", "datum", "frame")
ROUTE_ORDER = ("verified-result", "existing-function", "parameterized-procedure", "composition")
MODELING_ORDER = ("existing-model", "parameter-change", "script", "service", "guided-skill")
EXPECTED_ERRORS = (ValueError, KeyError, TypeError, OSError)


def identifier(value, label):
    require(isinstance(value, str) and IDENTIFIER.fullmatch(value), f"invalid {label}")
    return value


def identifiers(values, label, *, nonempty=False):
    require(type(values) is list and (values or not nonempty), f"invalid {label}")
    result = [identifier(item, label) for item in values]
    require(len(set(result)) == len(result), f"duplicate {label}")
    return result


def dependency_order(entries):
    """Return prerequisite-first IDs. Shared prerequisites are checked once."""
    return list(prerequisite_order(
        entries, entries, lambda dependency, ident: f"{ident}: unknown capability dependency {dependency}",
        lambda ident: f"capability dependency cycle at {ident}"))


def load(document=None, *, package=None):
    """Read static metadata only. Entry points are fixed known source operations."""
    from . import interface

    operation_contracts = interface.known()
    if document is None:
        document = json.loads(CONTRACT.read_bytes(), object_pairs_hook=unique_object)
    if package is None:
        package = json.loads((ROOT / "engineering-package.json").read_bytes(), object_pairs_hook=unique_object)
    require(type(document) is dict and document.keys() == {"version", "capabilities"}
            and type(document["version"]) is int and document["version"] == 1,
            "unsupported capability contract version")
    rows = document["capabilities"]
    require(type(rows) is list and rows, "expected capability entries")
    profiles = {item["id"] for item in package["components"] if item["kind"] == "profile"}
    known_components = {item["id"] for item in package["components"] if item["kind"] == "skill"}
    known_components.add(components.CAD_OWNER)
    files = set(package["files"])
    entries = {}
    for index, row in enumerate(rows):
        ident = row.get("id", index) if type(row) is dict else index
        try:
            require(type(row) is dict and row.keys() == ENTRY_FIELDS, "invalid declaration fields")
            identifier(ident, "capability ID")
            require(ident not in entries, "duplicate capability ID")
            require(type(row["revision"]) is int and row["revision"] > 0, "invalid revision")
            identifier(row["operation"], "operation")
            text(row["trigger"])
            require(type(row["constraints"]) is dict, "expected capability constraints")
            for key, value in row["constraints"].items():
                identifier(key, "constraint")
                require(type(value) in (str, bool, int) and (not isinstance(value, str) or value.strip()),
                        f"invalid constraint {key}")
            require(row["owner_profile"] is None if row["operation"] in OWNER_FREE
                    else row["owner_profile"] in profiles, "incompatible or unknown owner profile")
            for name in ("inputs", "outputs", "components", "evidence", "prerequisites", "checks", "invalidation_keys"):
                identifiers(row[name], name, nonempty=name in {"inputs", "outputs", "checks", "invalidation_keys"})
            unknown = set(row["components"]) - known_components
            require(not unknown, f"unknown required components: {', '.join(sorted(unknown))}")
            entry = ENTRY_POINTS.get(row["entry_point"])
            require(entry is not None and entry[0] in files, "unknown or unbundled entry point")
            _, operation, access, required_components, evidence, inputs, outputs = entry
            require(row["operation"] == operation and row["constraints"].get("access") == access,
                    "operation or access differs from entry point")
            command = row["entry_point"].split()
            if command[0] == "eng_sk" and command[1] != "control":
                stated = operation_contracts.get(command[1])
                require(stated is not None, f"no operation contract for eng_sk {command[1]}")
                require(access != "read-only" or stated.get("effect") in (None, "read"),
                        f"access differs from the operation contract of eng_sk {command[1]}")
            missing_components = set(required_components) - set(row["components"])
            require(not missing_components,
                    "missing required entry-point components: " + ", ".join(sorted(missing_components)))
            require(set(evidence) <= set(row["evidence"]), "missing required entry-point evidence")
            require(set(row["inputs"]) == set(inputs) and set(row["outputs"]) == set(outputs),
                    "input or output types differ from entry point")
        except EXPECTED_ERRORS as error:
            raise ValueError(f"capability {ident}: {error}") from error
        entries[ident] = row
    dependency_order(entries)
    return entries


def refusals(store, state, entries):
    """Return the reason why the policy or the user refuses each capability, or None."""
    local = "local" in policy.resolve(store, state)["locations"]
    result = {}
    for ident in dependency_order(entries):
        entry = entries[ident]
        reasons = [] if local or entry["operation"] in OWNER_FREE else ["local operation disallowed by policy"]
        reasons += filter(None, [components.skill_gaps(store, state, entry["components"])[0]])
        reasons += [f"prerequisite {name}: {result[name]}" for name in entry["prerequisites"] if result[name]]
        result[ident] = ". ".join(reasons) or None
    return result


def availability(store, state, entries, *, permission=True):
    """Check current policy and installed components without loading procedure bodies.

    With permission=False the result holds only what is installed. `refusals` then gives the policy.
    """
    effective = policy.resolve(store, state)
    result = {}
    package = json.loads((ROOT / "engineering-package.json").read_bytes(), object_pairs_hook=unique_object)
    skill_paths = {row["id"]: ROOT / row["path"] for row in package["components"] if row["kind"] == "skill"}
    installed_cad = components.installed_cad(
        store.project, selected=components.CAD_OWNER, include_path=True,
    ) if any(
        components.CAD_OWNER in row["components"] for row in entries.values()
    ) else {}
    for ident in dependency_order(entries):
        entry = entries[ident]
        reason = "available"
        try:
            operation = entry["operation"]
            if permission and operation not in OWNER_FREE:
                require(effective["harness"], "harness off")
                require("local" in effective["locations"], "local operation disallowed by policy")
            for preceding in entry["prerequisites"]:
                require(result[preceding]["available"],
                        f"prerequisite {preceding}: {result[preceding]['reason']}")
            if entry["components"] and permission:
                components.require_skills(store, state, *entry["components"])
            elif missing := components.skill_gaps(store, state, entry["components"])[1]:
                raise ValueError(missing)
            for component in entry["components"]:
                if component in skill_paths:
                    metadata = skill_paths[component]
                    require(metadata.is_file() and metadata.resolve() == metadata,
                            f"missing verified skill file: {component}")
            if operation in state["active"]:
                _, snapshot = registry.snapshot_for(state, operation)
            else:
                snapshot = None
            if components.CAD_OWNER in entry["components"]:
                name = operation.removeprefix("cad-")
                if entry["constraints"]["access"] == "project-runner":
                    from .procedure import verified_cad_reader

                    installed = installed_cad.get(components.CAD_OWNER)
                    require(installed is not None, f"missing verified installed package for {operation}")
                    reader = verified_cad_reader(installed["manifest_path"], name)
                    require(reader["runner"] == "project", f"missing verified project reader for {operation}")
                else:
                    reader = (snapshot or {}).get("contract", {}).get("cad_reader")
                    require(type(reader) is dict and reader.get("operation") == name
                            and reader.get("runner") == "isolated",
                            f"missing active verified reader for {operation}")
        except EXPECTED_ERRORS as error:
            reason = str(error)
        result[ident] = {"available": reason == "available", "reason": reason}
    return result


def inventory(store, state=None, *, entries=None):
    if state is None:
        state = store.snapshot()
    if entries is None:
        entries = load()
    current = availability(store, state, entries)
    return [dict(id=ident, operation=row["operation"], revision=row["revision"],
                 owner_profile=row["owner_profile"], access=row["constraints"]["access"],
                 entry_point=row["entry_point"], **current[ident])
            for ident, row in entries.items()]


def compatibility(producer, consumer, *, required=()):
    """Compare provided interface facts exactly. Missing applicable facts stay unknown."""
    require(isinstance(producer, dict) and isinstance(consumer, dict), "expected interface records")
    require(set(required) <= set(INTERFACE_FIELDS), "unknown interface comparison field")
    applicable = {"type", *required} | ((producer.keys() | consumer.keys()) & set(INTERFACE_FIELDS))
    missing, mismatch = [], []
    for field in INTERFACE_FIELDS:
        if field not in applicable:
            continue
        left, right = producer.get(field), consumer.get(field)
        allowed = (str, int) if field == "version" else (str,)
        if any(value is None or (isinstance(value, str) and not value.strip()) for value in (left, right)):
            missing.append(field)
        elif type(left) not in allowed or type(right) is not type(left) or left != right:
            mismatch.append(field)
    status = "BLOCKED" if mismatch else "UNKNOWN" if missing else "PASS"
    return dict(status=status, missing=missing, mismatched=mismatch,
                reason="incompatible interface" if mismatch else "missing interface evidence" if missing else "matching interface")


SCOPE_FIELDS = ("stage-id", "detail", "stop-condition")


def entry_scope(entry):
    constraints = entry["constraints"]
    scope = {name.replace("-", "_"): constraints[name] for name in SCOPE_FIELDS if name in constraints}
    scope["stage_constraints"] = {name: value for name, value in constraints.items()
                                  if name not in ("access", *SCOPE_FIELDS)}
    return scope


def stage_mismatch(candidate, stage):
    stage = stage or {}
    if stage.get("stopped"):
        return "stage stopped"
    if any(key in candidate and candidate[key] != stage.get(key)
           for key in ("stage_id", "detail", "stop_condition")):
        return "stage, detail or stop condition differs"
    if any(stage.get("constraints", {}).get(key) != value
           for key, value in candidate.get("stage_constraints", {}).items()):
        return "project or stage constraint differs"
    return None


def select(candidates, *, stage=None, owner=None, modeling=False):
    """Order assessed choices. This function returns a description, never an action.

    `alternatives` holds each candidate that is neither selected nor in `withheld`.
    """
    order = MODELING_ORDER if modeling else ROUTE_ORDER
    withheld, alternatives, selected = [], [], None
    candidates = tuple(candidates)
    ranked = [row for kind in order for row in candidates if row.get("kind") == kind]
    for candidate in [*ranked, *(row for row in candidates if row.get("kind") not in order)]:
        reason = candidate.get("reason", "missing applicability evidence")
        status = candidate.get("status", "UNKNOWN")
        if scope_issue := stage_mismatch(candidate, stage):
            status, reason = "BLOCKED", scope_issue
        if selected is not None or candidate.get("kind") not in order:
            alternatives.append(dict(id=candidate.get("id"), kind=candidate.get("kind"), status=status, reason=reason))
        elif status == "PASS":
            selected = dict(status="PASS", selected=candidate, reason=reason)
        else:
            withheld.append(dict(id=candidate.get("id"), status=status, reason=reason))
    result = selected or dict(status="UNKNOWN", selected=None,
                              reason="decision owner must resolve missing applicability evidence")
    return dict(result, withheld=withheld, alternatives=alternatives, owner_profile=owner)


def evidence_pin(pin):
    require(type(pin) is dict and set(pin) <= {"id", "revision", "sha256"} and "id" in pin,
            "invalid evidence pin")
    text(pin["id"], strict=True)
    revision = pin.get("revision")
    checksum = pin.get("sha256")
    require(revision is None or type(revision) is int or (type(revision) is str and revision.strip()),
            "invalid evidence revision")
    require(checksum is None or (type(checksum) is str and re.fullmatch(r"[a-f0-9]{64}", checksum)),
            "invalid evidence digest")
    require(revision is not None or checksum is not None, "evidence needs revision or digest")
    return pin


def plan_reference(reference, stage, sources, *, store=None, state=None, entries=None):
    """Validate an explicit plan binding without granting authority or resolving legacy stages."""
    require(type(reference) is dict and reference.keys() == {"id", "revision", "evidence"},
            "expected capability id, revision and evidence")
    entries = load() if entries is None else entries
    ident = identifier(reference["id"], "capability ID")
    require(ident in entries, f"unknown capability {ident}")
    capability = entries[ident]
    require(type(reference["revision"]) is int and reference["revision"] == capability["revision"],
            f"stale revision of capability {ident}")
    require(stage.get("operation", stage.get("method")) == capability["operation"],
            f"stage operation differs from capability {ident}")
    supplied = reference["evidence"]
    require(type(supplied) is dict, "expected evidence pins by requirement")
    missing = set(capability["evidence"]) - supplied.keys()
    require(not missing, f"missing capability evidence: {', '.join(sorted(missing))}")
    for requirement, item in supplied.items():
        identifier(requirement, "evidence requirement")
        pin = evidence_pin(item)
        source = sources.get(pin["id"], {})
        require(all(source.get(key) == value for key, value in pin.items()),
                f"capability evidence {requirement}: missing or stale {pin['id']}")
    if store is not None:
        state = store.snapshot() if state is None else state
        current = availability(store, state, entries)[ident]
        require(current["available"], f"capability {ident}: {current['reason']}")
    return reference


def verified_candidate(store, state, operation, job, data, conditions, input_versions):
    """Apply the existing job and procedure checks to a prior local result."""
    from . import operations

    require(job.get("operation") == operation, "operation differs")
    require(job.get("status") == "VERIFIED" and "result" in job, "verified result unavailable")
    require(not operations.rejected_result(job, state), "recorded engineering verdict rejects result reuse")
    require(job.get("input_digest") == digest(data), "input digest differs")
    request = job["request"]
    require(request["input"] == data, "input differs")
    require(request.get("conditions", {}) == conditions, "input conditions differ")
    for key, value in input_versions.items():
        require(request["input"].get("input_versions", {}).get(key) == value, f"input version differs: {key}")
    require(job.get("output_digest") == digest(job["result"]), "output digest differs")
    require(state["active"].get(operation) == job.get("revision"), "active procedure revision differs")
    require(job.get("evidence_digest") == digest({}), "current catalogue evidence required for reuse")
    if "output_path" in request:
        path = operations.target(store, request["output_path"])
        require(path.is_file() and digest(path.read_bytes()) == job["output_digest"],
                "stored output digest differs")
    operations.check(store, state, job)


def procedure_skills(contract):
    """Return the components that a stored procedure needs for a run, and those that its review already covers."""
    keys = (*ROUTED_COMPONENTS, *components.reader_skills(contract["operation"]),
            *(["software-engineering"] if contract["role"] == "software-engineer" else []))
    return keys, (components.CAD_OWNER,) if contract.get("cad_reader") else ()


def require_procedure_skills(store, state, contract):
    """Check the components that a stored procedure needs for a run."""
    keys, trusted = procedure_skills(contract)
    components.require_skills(store, state, *keys, trusted=trusted)


def input_gap(contract, data):
    """Return the reason of a missing typed input or None. A wrong typed input raises ValueError."""
    try:
        registry.check_input(contract, data)
    except registry.Mismatch as error:
        if error.missing:
            return str(error)
        raise
    return None


def procedure_gap(snapshot, conditions, data, *, typed):
    """Return the reason why a stored procedure is not confirmed for a request, or None. A false condition raises."""
    from . import procedure

    contract = snapshot["contract"]
    missing = []
    for key, value in contract.get("require_input", {}).items():
        parent, name = registry.locate(data, key)
        if parent is None:
            missing.append(key)
        else:
            require(parent[name] == value, f"inapplicable input {key}")
    gap = input_gap(contract, data) if typed else None
    if gap or missing:
        return gap or "missing input " + " and ".join(missing)
    row = dict(procedure.statement(snapshot)["fields"], kind="procedure", id=contract["operation"], inputs=None)
    stated, _ = procedure.stated_conditions(row, dict(conditions=conditions))
    unknown = procedure.applicability(stated)["unknown"]
    return "open condition: " + " ".join(item["condition"] for item in unknown) if unknown else None


def resolve(store, operation, *, input_data=None, conditions=None, input_versions=None,
            evidence=None, input_types=(), links=(), stage=None, owner=None, state=None):
    """Assess current source routes using verified state and explicit interface evidence."""
    state = store.snapshot() if state is None else state
    entries = load()
    matching = [row for row in entries.values() if row["operation"] == operation]
    current = availability(store, state, entries)
    denied = [current[row["id"]]["reason"] for row in matching if not current[row["id"]]["available"]]
    all_denied = bool(matching) and len(denied) == len(matching)
    data = {} if input_data is None else input_data
    conditions = {} if conditions is None else conditions
    versions = {} if input_versions is None else input_versions
    pins = {} if evidence is None else evidence
    input_types = {"project-state", *(identifier(value, "input type") for value in input_types)}
    candidates = []
    owner = None if operation in OWNER_FREE else owner or (matching[0]["owner_profile"] if matching else None)
    if input_data is not None:
        for ident, job in state["jobs"].items():
            if job.get("operation") != operation:
                continue
            candidate = dict(kind="verified-result", id=ident, status="PASS", reason="verified result for matching input")
            try:
                require(not all_denied, "; ".join(denied))
                verified_candidate(store, state, operation, job, data, conditions, versions)
            except EXPECTED_ERRORS as error:
                candidate.update(status="BLOCKED", reason=str(error))
            candidates.append(candidate)
    for row in matching:
        access = current[row["id"]]
        missing = [key for key in row["evidence"] if key not in pins]
        for key in set(row["evidence"]) & pins.keys():
            try:
                evidence_pin(pins[key])
            except EXPECTED_ERRORS:
                missing.append(key)
        gaps = []
        if missing:
            gaps.append("missing evidence: " + ", ".join(sorted(missing)))
        absent_inputs = set(row["inputs"]) - input_types
        if absent_inputs:
            gaps.append("missing inputs: " + ", ".join(sorted(absent_inputs)))
        status = "BLOCKED" if not access["available"] else "UNKNOWN" if gaps else "PASS"
        reason = access["reason"] if not access["available"] else ("; ".join(gaps) or "available source entry point")
        candidates.append(dict(kind="existing-function", id=row["id"], status=status, reason=reason,
                               revision=row["revision"], entry_point=row["entry_point"],
                               access=row["constraints"]["access"], **entry_scope(row)))
    if operation in state["active"]:
        try:
            require(not all_denied, "; ".join(denied))
            revision, snapshot = registry.snapshot_for(state, operation)
            checked = policy.resolve(store, state)
            require(checked["harness"], "harness off")
            contract = snapshot["contract"]
            require_procedure_skills(store, state, contract)
            missing = set(contract["conditions"]) - conditions.keys()
            if missing:
                candidates.append(dict(kind="parameterized-procedure", id=operation, status="UNKNOWN",
                                       reason="missing procedure conditions: " + ", ".join(sorted(missing))))
            else:
                require(contract["conditions"] == conditions, "procedure conditions differ")
                gap = procedure_gap(snapshot, conditions, data, typed=input_data is not None)
                scope = {key: contract[key] for key in ("stage_id", "detail", "stop_condition", "stage_constraints")
                         if key in contract}
                candidates.append(dict(kind="parameterized-procedure", id=operation,
                                       status="UNKNOWN" if gap else "PASS", revision=revision,
                                       reason=gap or "verified active procedure for matching conditions", **scope))
            owner = owner or contract["role"]
        except EXPECTED_ERRORS as error:
            candidates.append(dict(kind="parameterized-procedure", id=operation, status="BLOCKED", reason=str(error)))
    if links:
        assessed = []
        previous = None
        for link in links:
            producer = entries[link["producer"]]
            consumer = entries[link["consumer"]]
            if previous is not None:
                require(producer["id"] == previous, "composition chain is disconnected")
            producer_inputs = input_types | ({previous_type} if previous is not None else set())
            previous = consumer["id"]
            previous_type = link["input"].get("type")
            result = compatibility(link["output"], link["input"], required=link.get("required", ()))
            missing_input = ((set(producer["inputs"]) - producer_inputs)
                             | (set(consumer["inputs"]) - input_types - {previous_type}))
            if missing_input and result["status"] == "PASS":
                result.update(status="UNKNOWN", reason="missing composition inputs: " + ", ".join(sorted(missing_input)))
            for interface, allowed in ((link["output"], producer["outputs"]), (link["input"], consumer["inputs"])):
                if "type" in interface and interface["type"] not in allowed:
                    result.update(status="BLOCKED", reason="interface type is outside its capability contract",
                                  mismatched=list(dict.fromkeys([*result["mismatched"], "type"])))
            for row in (producer, consumer):
                access = current[row["id"]]
                if not access["available"]:
                    result.update(status="BLOCKED", reason=access["reason"])
                elif scope_issue := stage_mismatch(entry_scope(row), stage):
                    result.update(status="BLOCKED", reason=f"{row['id']}: {scope_issue}")
                for key in row["evidence"]:
                    try:
                        evidence_pin(pins[key])
                    except EXPECTED_ERRORS:
                        if result["status"] == "PASS":
                            result.update(status="UNKNOWN", reason=f"missing evidence: {key}")
            assessed.append(result)
        require(consumer["operation"] == operation, "composition does not answer the requested operation")
        combined = next((row for row in assessed if row["status"] == "BLOCKED"), None)
        combined = combined or next((row for row in assessed if row["status"] == "UNKNOWN"), None)
        combined = combined or {"status": "PASS", "reason": "compatible verified dependencies"}
        candidates.append(dict(kind="composition", id=operation, interfaces=assessed, **combined))
    return select(candidates, stage=stage, owner=owner)

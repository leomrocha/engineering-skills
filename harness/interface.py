"""One contract and one call for each operation of the launcher.

The rows `operations` of contracts/engineering-commands.json state each operation. The terminal (harness/cli.py) and the action
service (harness/action_mcp.py) are adapters of these rows, and a Python program uses `contract`, `call` and `failed`.
"""

from difflib import get_close_matches
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess

from . import commands, incidents, operations, policy
from .state import digest, project_binding, project_root, require, settings_file, unique_object

ROOT = Path(__file__).resolve().parents[1]
SIDES = ("terminal", "action_service", "library")
FIELDS = ("summary", "effect", "authorization", "inputs", "reply", "refusals", "reads")
TYPES = {
    "text": ("text", lambda value: type(value) is str),
    "integer": ("an integer", lambda value: type(value) is int),
    "count": ("a positive number or all", lambda value: value == "all" or type(value) is int and value > 0),
    "flag": ("true or false", lambda value: type(value) is bool),
    "object": ("a JSON object", lambda value: type(value) is dict),
    "list": ("a list of texts", lambda value: type(value) in (list, tuple) and all(type(item) is str for item in value)),
    "any": ("a value", lambda value: True),
}
SCHEMA = {
    "text": {"type": "string"},
    "integer": {"type": "integer"},
    "count": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "string", "enum": ["all"]}]},
    "flag": {"type": "boolean"},
    "object": {"type": "object"},
    "list": {"type": "array", "items": {"type": "string"}},
    "any": {},
}
OTHER_CATALOGUES = {
    "control families": "eng_sk /eng_sk_help",
    "stored procedures and capabilities of a project": "eng_sk_procedure catalogue",
    "tools of the knowledge server": "the reply of the server engineering-knowledge to tools/list",
}
# The errors that the terminal turns into a refusal.
REFUSALS = (ValueError, KeyError, TypeError, OSError, ImportError, subprocess.SubprocessError)


def load(path=commands.PATH, *, source=None):
    """Return the rows by name. A row can leave out each field except its name."""
    rows = {}
    raw = path.read_bytes() if source is None else source
    for number, row in enumerate(json.loads(raw, object_pairs_hook=unique_object).get("operations", ()), 1):
        name = row.get("name")
        require(type(name) is str and name, f"operation row {number}: expected a name")
        require(name not in rows, f"operation {name}: the name occurs two times")
        unknown = sorted(set(row.get("interfaces", {})) - set(SIDES))
        require(not unknown, f"operation {name}: unknown interface {', '.join(unknown)}")
        rows[name] = row
    for name, row in rows.items():
        for item in row.get("inputs", ()):
            unknown = sorted(set(item.get("found_by", ())) - rows.keys())
            require(not unknown, f"operation {name}, input {item.get('name')}: found_by names the unknown operation {', '.join(unknown)}")
    return rows


@lru_cache(maxsize=None)
def _catalogue_source():
    return commands.PATH.read_bytes()


@lru_cache(maxsize=None)
def known():
    """Return the rows that this process loaded."""
    return load(source=_catalogue_source())


def current_contract():
    """Check that the loaded contract source is still current before an effect."""
    try:
        return commands.PATH.read_bytes() == _catalogue_source()
    except OSError:
        return False


def shown(value):
    """Return a text of the caller for a message, or nothing for a text that a refusal cannot show."""
    value = ascii(value)
    value = value if len(value) <= 60 else value[:57] + "..."
    return " " + value if operations.safe_failure(ValueError(value))["reason"] == value else ""


def find(name):
    rows = known()
    if type(name) is str and name in rows:
        return rows[name]
    near = get_close_matches(name, rows, n=3, cutoff=0.5) if type(name) is str else []
    raise ValueError(f"unknown operation{shown(name)}. " + (f"Nearest names: {', '.join(near)}. " if near else "")
                     + "List each name with: eng_sk contract")


def form(row, side):
    """Return the statement of one interface. An interface that the row does not name is not offered."""
    stated = row.get("interfaces", {}).get(side)
    return {"absent": "The contract states no form for this interface."} if stated is None else stated


def offered(row, side):
    """Return the inputs that one interface accepts, in the order of the row."""
    names = form(row, side).get("inputs")
    items = [item for item in row.get("inputs", ()) if names is None or item["name"] in names]
    versions = row.get("versioning", {}).get("versions", {})
    return [dict(item, choices=list(versions)) if item["name"] == "operation_version" and versions else item
            for item in items]


def version_metadata(row):
    versioning = row.get("versioning")
    if versioning is None:
        return {}
    versions = versioning["versions"]
    return dict(capability_id=versioning["capability_id"], **{
        f"{access}_versions": [name for name, spec in versions.items() if spec["access"] == access]
        for access in ("read", "write", "dispatch")
    })


def version_help(row, side):
    metadata = version_metadata(row)
    if not metadata:
        return ""
    items = {item["name"]: item for item in offered(row, side)}
    label = lambda name: items[name].get("option", name) if side == "terminal" else name
    versions = row["versioning"]["versions"]
    required = [
        f"{label('operation_version')} {name} requires " + ", ".join(map(label, spec["required"])) + "."
        for name, spec in versions.items() if spec["required"]
    ]
    selectors = ", ".join(f"{access} {', '.join(metadata[f'{access}_versions']) or 'none'}"
                          for access in ("read", "write", "dispatch"))
    default = row["versioning"].get("default")
    omission = (f"Omitting {label('operation_version')} selects version {default}." if default else
                f"Omit {label('operation_version')} for legacy behavior.")
    return " ".join([f"Capability {metadata['capability_id']}. Supported versions: {selectors}.",
                     *required, omission])


def _version_inputs(row, given):
    versioning = row.get("versioning")
    if versioning is None:
        return []
    versions = versioning["versions"]
    version = given.get("operation_version", versioning.get("default"))
    if version is not None:
        if not isinstance(version, str) or version not in versions:
            return []  # The ordinary type and choice validators supply this error.
        spec = versions[version]
        allowed = {"operation_version", *spec["required"], *spec["optional"]}
        return ([f"operation_version {version}: missing input {key}" for key in spec["required"] if key not in given]
                + [f"operation_version {version}: input {key} is unavailable"
                   for key in sorted(given.keys() - allowed)])
    keys = {key for spec in versions.values() for key in (*spec["required"], *spec["optional"])}
    legacy = {item["name"] for item in row["inputs"] if item.get("legacy", True)}
    return [f"input {key} requires operation_version" for key in sorted(given.keys() & (keys - legacy))]


def groups(row, side):
    """Return the alternative groups of inputs that one interface accepts."""
    names = {item["name"] for item in offered(row, side)}
    return [group for group in row.get("one_of", ()) if names.issuperset(group)]


def required(row, side):
    """Return the names of the inputs that each call of one interface needs."""
    choices = groups(row, side)
    needed = {item["name"] for item in offered(row, side) if item.get("required")}
    needed.update(choices[0] if len(choices) == 1 else ())
    return [item["name"] for item in offered(row, side) if item["name"] in needed]


def wrong_value(item, value):
    """Return the defect of one given value, or None."""
    expected, holds = TYPES[item.get("type", "text")]
    if not holds(value):
        if item.get("type") == "count":
            return f"{item['name']} must be a positive number or all"
        return f"{item['name']}: expected {expected}"
    if "nargs" in item and len(value) != item["nargs"]:
        return f"{item['name']}: expected {item['nargs']} texts"
    for part in value if type(value) in (list, tuple) else (value,):
        if "choices" in item and part not in item["choices"]:
            return f"unknown {item['name'].replace('_', ' ')}{shown(part)}, choose from {', '.join(item['choices'])}"
    return None


def inputs(name, given, side="library"):
    """Return the checked inputs with their defaults. One message names each missing, unknown and wrong input."""
    row = find(name)
    require(given is None or isinstance(given, dict), f"{name}: expected an object with the inputs")
    given = {key: value for key, value in (given or {}).items() if value is not None}
    accepted = {item["name"]: item for item in offered(row, side)}
    elsewhere = {item["name"]: item["reason"] for item in form(row, side).get("without", ())}
    needed, choices = required(row, side), groups(row, side)
    problems = [f"missing input {key}" for key in needed if key not in given]
    for key in given:
        if key not in accepted:
            problems.append(f"input {key} is not offered here. {elsewhere[key]}" if key in elsewhere else f"unexpected input{shown(key)}")
    problems += [defect for key, value in given.items() if key in accepted and (defect := wrong_value(accepted[key], value))]
    if len(choices) > 1:
        held = given.keys() & {key for group in choices for key in group}
        if held not in [set(group) for group in choices]:
            problems.append(row.get("one_of_reason") or "give " + ", or ".join(" and ".join(group) for group in choices))
    exclusive = {}
    for key, value in given.items():
        if key in accepted and "exclusive" in accepted[key] and value is not False:
            exclusive.setdefault(accepted[key]["exclusive"], []).append(key)
    problems += [row.get("exclusive_reasons", {}).get(group, f"give only one of {', '.join(keys)}")
                 for group, keys in exclusive.items() if len(keys) > 1]
    problems += _version_inputs(row, given)
    require(not problems, "; ".join(problems))
    defaults = {key: item["default"] for key, item in accepted.items() if "default" in item}
    versioning = row.get("versioning", {})
    if "operation_version" in accepted and versioning.get("default") is not None:
        defaults["operation_version"] = versioning["default"]
    return defaults | given


def tool_schema(name):
    """Return the input schema of the tool of one operation."""
    row, properties = find(name), {}
    for item in offered(row, "action_service"):
        entry = properties[item["name"]] = json.loads(json.dumps(SCHEMA[item.get("type", "text")]))
        if entry.get("type") == "array" and "nargs" in item:
            entry.update(minItems=item["nargs"], maxItems=item["nargs"])
        if "choices" in item:
            entry.get("items", entry)["enum"] = item["choices"]
    schema = dict(type="object", properties=properties, required=required(row, "action_service"),
                  additionalProperties=False)
    if versioning := row.get("versioning"):
        default = versioning.get("default")
        if default is not None:
            properties["operation_version"]["default"] = default
        version_only = [item["name"] for item in offered(row, "action_service") if not item.get("legacy", True)]
        clauses = []
        if version_only and default is None:
            clauses.append({"if": {"not": {"required": ["operation_version"]}},
                            "then": {"not": {"anyOf": [{"required": [key]} for key in version_only]}}})
        exclusive_groups = {}
        for item in offered(row, "action_service"):
            if group := item.get("exclusive"):
                exclusive_groups.setdefault(group, []).append(item["name"])
        for keys in exclusive_groups.values():
            clauses.extend({"not": {"required": [left, right]}}
                           for index, left in enumerate(keys) for right in keys[index + 1:])
        for version, spec in versioning["versions"].items():
            allowed = {"operation_version", *spec["required"], *spec["optional"]}
            then = {"required": spec["required"]}
            if excluded := [key for key in properties if key not in allowed]:
                then["not"] = {"anyOf": [{"required": [key]} for key in excluded]}
            selector = {"properties": {"operation_version": {"const": version}}}
            if version != default:
                selector["required"] = ["operation_version"]
            clauses.append({"if": selector, "then": then})
        schema["allOf"] = clauses
    return schema


def tool_list(*, store=None):
    """Return the tools of the action service. The form of a tool can state its own summary, effect and authorization."""
    result = []
    for tool, name in tools().items():
        contract = find(name)
        stated = dict(contract, **form(contract, "action_service"))
        if stated.get("requires_project_graph"):
            from . import project_graph

            if store is None:
                continue
            try:
                project_graph.owner_scope(store)
            except (OSError, ValueError):
                continue
        texts = [lead + stated[key][:1].upper() + stated[key][1:].rstrip(".") + "."
                 for key, lead in (("summary", ""), ("authorization", "Authorization: ")) if stated.get(key)]
        if description := version_help(contract, "action_service"):
            texts.append(description)
        entry = dict(name=tool, description=" ".join(texts), inputSchema=tool_schema(name),
                     annotations=dict(readOnlyHint=stated.get("effect") == "read", openWorldHint=False))
        if metadata := version_metadata(stated):
            entry["_meta"] = metadata
        result.append(entry)
    return result


def tools():
    """Return the operations that the action service offers, by the name of their tool."""
    return {form(row, "action_service")["tool"]: name for name, row in known().items()
            if "tool" in form(row, "action_service")}


def tool_operation(tool):
    """Return the operation of a tool. The refusal for an operation without a tool gives the reason and the terminal command."""
    present = tools()
    if type(tool) is str and tool in present:
        return present[tool]
    plain = lambda value: value.replace("-", "_").replace(".", "_")
    for name, row in known().items():
        if type(tool) is str and plain(tool) == "eng_sk_" + plain(name):
            side = form(row, "action_service")
            command = form(row, "terminal").get("command")
            raise ValueError(f"the action service has no tool for {name}. {side.get('absent')}"
                             + (f" Terminal command: {command}" if command else ""))
    raise ValueError("unknown operation")


def statement(row, capabilities):
    """Return one row of the contract with each interface and the fields that nothing states."""
    sides = {}
    for side in SIDES:
        stated = form(row, side)
        if "absent" in stated:
            sides[side] = dict(offered=False, reason=stated["absent"])
            continue
        sides[side] = dict(offered=True, **stated)
        sides[side].update(inputs=[item["name"] for item in offered(row, side)], required=required(row, side))
    result = dict({key: value for key, value in row.items() if key != "interfaces"}, interfaces=sides,
                  absent=[key for key in FIELDS if row.get(key) is None])
    if "inputs" in row:
        result["inputs"] = [dict(item, type=item.get("type", "text"), required=bool(item.get("required"))) for item in row["inputs"]]
    if found := capabilities.get(row["name"]):
        result["capabilities"] = found
    # Describe the callable boundary. Availability and consent still come from the project.
    result["compatibility"] = version_metadata(row) or dict(read_versions=[], write_versions=[], dispatch_versions=[])
    result["compatibility"]["legacy"] = True
    result["contract_sources"] = dict(schema="contracts/engineering-commands.json",
                                      vocabulary="contracts/vocabulary.json",
                                      transport="harness/interface.py",
                                      effect_policy="harness/policy.py")
    return result



def contract_binding(store):
    """Return the selected command contract's binding state and an internal binding pin."""
    try:
        if store is not None:
            binding = project_binding(store.project)
        elif os.environ.get("ENGINEERING_SKILLS_BINDING"):
            binding = project_binding(project_root())
        else:
            binding = None
        if binding is None:
            return "unbound", None
        raw = binding.read_bytes()
        declared = json.loads(raw, object_pairs_hook=unique_object)
        relative = Path(declared["runtime_path"])
        require(relative.is_relative_to(Path(".engineering-skills", "runtime")) and ".." not in relative.parts,
                "unsupported project runtime location")
        runtime = binding.parent.parent / relative
        manifest = json.loads((ROOT / "engineering-package.json").read_bytes())
        if runtime.resolve(strict=True) == ROOT and (
                declared["code_sha256"]["contracts/engineering-commands.json"] == digest(_catalogue_source())
                and declared["package_version"] == manifest["version"]):
            return "contract_pinned", digest(raw)
        return "different_runtime", None
    except (OSError, KeyError, TypeError, ValueError):
        return "unavailable", None


def runtime_contract(store=None, *, binding_state=None):
    """Identify the serving package and loaded contract without exposing local paths."""
    if binding_state is None:
        binding_state, _ = contract_binding(store)
    contract = _catalogue_source()
    manifest = json.loads((ROOT / "engineering-package.json").read_bytes())
    return dict(package_version=manifest["version"], contract_version=1, contract_digest=digest(contract),
                project_binding=binding_state, contract_current=current_contract(), encoding="json")


def contract(name=None, *, store=None):
    """Return the contract of one operation or of each operation. It reads no journal and changes nothing."""
    from .capabilities import load as registered

    rows = known().values() if name is None else [find(name)]
    capabilities = {}
    for ident, entry in registered().items():
        program, operation, *_ = entry["entry_point"].split()
        if program == "eng_sk" and operation != "control":
            capabilities.setdefault(operation, []).append(
                {"id": ident, **{key: entry[key] for key in ("revision", "operation", "entry_point", "evidence", "inputs", "outputs")}})
    # A caller can change its reply without an effect on the next one.
    return json.loads(json.dumps(dict(status="FOUND", version=1, total=len(rows), runtime=runtime_contract(store),
                                      operations=[statement(row, capabilities) for row in rows], other_catalogues=OTHER_CATALOGUES)))


def failed(name, value):
    """True for a reply without a usable result. The terminal then gives exit code 1 and the action service isError."""
    status = value.get("status")
    if name.startswith("procedure."):
        return False  # Each reply reaches the goal of the command, also the reply on a blocked request.
    if name == "evaluate":
        return not value.get("applicable")
    if name == "recall" and "operation_version" in value:
        return status == "UNAVAILABLE"
    if name == "delegate":
        return status not in {"READY", "BUILT"} and value.get("result") != "PASS"
    if name == "recover" and status == "INTERRUPTED":
        return False  # The command reached its goal.
    return bool(operations.lacks_result(value) or value.get("claim_state") == "ENDED"
                or (status == "HANDED_OFF" or value.get("open_effects")) and name in {"execute", "resume"}
                or status == "CANCELLED" and name in {"execute", "resume", "dispatch"})


def run_available(store, job, data):
    """Run the registered entry point that `operations.prepare` found, or return its description."""
    from .cli import control, plan_request, render_report

    capability = job.get("capability", {})
    ident, entry_point, access = (capability.get(key) for key in ("id", "entry_point", "access"))
    handlers = {
        "eng_sk control /eng_sk_status": "/eng_sk_status",
        "eng_sk control /eng_sk_skills list": "/eng_sk_skills list",
    }
    if entry_point in handlers:
        return control(store, handlers[entry_point])
    data = data.get("input", {}) if type(data) is dict else {}
    if (ident, entry_point, access) == ("catalog-dependency-expansion", "catalog impact", "read-only"):
        if type(data) is dict and {"kb", "kind", "id", "revision"} <= data.keys():
            from mcp_catalog import coordinator
            from resources import query

            args = dict(kb=data["kb"], kind=data["kind"], id=data["id"], rev=data["revision"])
            if "snapshot" in data:
                args["snapshot"] = data["snapshot"]
            with coordinator(None, query, project=store.project, session_id=store.session) as (call_tool, _):
                return dict(status="AVAILABLE", capability=capability, result=call_tool(None, "impact", args))
    if (ident, entry_point, access) == ("pinned-compatibility", "eng_sk evaluate", "read-only"):
        if type(data) is dict and {"kb", "id", "revision", "snapshot", "scope", "facts"} <= data.keys():
            pin = dict(kb=data["kb"], id=data["id"], rev=data["revision"], snapshot=data["snapshot"], scope=data["scope"])
            return operations.evaluate_resource(store, pin, {"facts": data["facts"]})
    if (ident, entry_point) == ("planning", "eng_sk plan"):
        return plan_request(store, data)
    if (ident, entry_point) == ("report-rendering", "eng_sk report"):
        return render_report(store, data)
    if (ident, entry_point) == ("planned-operation", "eng_sk prepare"):
        return operations.prepare(store, data["operation"], data["request"])
    return job


# The states of a prepared request that `continue_goal` reads. AVAILABLE names a registered entry point without a job.
JOB_STATES = {"PENDING", "BLOCKED", "VERIFIED", "FAILED", "INTERRUPTED", "CONFLICT", "QUARANTINED", "CLAIMED", "HANDED_OFF"}


def _view(value, given):
    return operations.compact_job(value) if given.get("response_mode") == "compact" and "operation" in value else value


def _execute(store, given, side):
    service = side == "action_service"
    if "request_id" in given:
        return _view(operations.continue_goal(store, given["request_id"], resume=False, via_mcp=service), given)
    data = given["data"]
    job = operations.prepare(store, given["operation"], data)
    if job.get("request_id") and job.get("status") in JOB_STATES:
        job = operations.continue_goal(store, job["request_id"], prepared_reply=job)
    elif job["status"] == "AVAILABLE":
        return run_available(store, job, data)
    return _view(job, given)


def _resume(store, given, side):
    return _view(operations.continue_goal(store, given["request_id"], resume=True, via_mcp=side == "action_service"), given)


def _status(store, given, side):
    since, reference = given.get("since"), given.get("reference")
    require(not (since or reference) or given.get("detail") == "task", "use --detail task")
    return operations.job_action(store, "status", given["request_id"], detail=given.get("detail"), since=since,
                                 reference=reference, via_mcp=side == "action_service")


def _summary(store, given, side):
    return _view(_status(store, given, side), dict(response_mode="compact"))


def _inspect(store, given, side):
    from .capabilities import inventory

    state = store.snapshot()
    value = dict(policy=policy.resolve(store, state), active=state["active"])
    return value if side == "action_service" else dict(
        value, history=state["history"], jobs={key: row["status"] for key, row in state["jobs"].items()},
        capabilities=inventory(store, state))


def _decide(store, given, side):
    require("action" not in given["data"],
            "an owner decision with the field action needs the confirmation of the owner at an interactive terminal: eng_sk decide")
    return operations.decide(store, given["data"])


def _control(store, given, side):
    from .cli import control

    return control(store, given["command"], given.get("data"))


def _plan(store, given, side):
    from .cli import plan_request

    return plan_request(store, given.get("case", given.get("data")))


def _report(store, given, side):
    from .cli import render_report

    return render_report(store, given["data"])


def _evaluate(store, given, side):
    pin = dict(id=given["resource"], kb=given["kb"], rev=given["revision"], snapshot=given["snapshot"], scope=given["scope"])
    if "edition" in given or "locator" in given:
        require("edition" in given and "locator" in given, "supply both --edition and --locator")
        pin.update(edition=given["edition"], locator=given["locator"])
    return operations.evaluate_resource(store, pin, given["data"])


def _confirm_vpn(store, given, side):
    with store.transaction() as state:
        policy.confirm(store, state, given.get("scope"))
        return dict(confirmed=True, confirmed_scope=given.get("scope"), holds_for="project")


def _budget(store, given, side):
    budget = given["data"]
    require(all(type(amount) is int and amount >= 0 for amount in budget.values()), "invalid budget")
    with store.transaction() as state:
        state["budget"] = budget
        state["generation"] += 1
        return dict(budget=budget)


def _dispatch(store, given, side):
    from . import dispatch

    return dispatch.dispatch(store, given["data"], given.get("resume", False))


def _reconcile(store, given, side):
    from . import dispatch

    return dispatch.reconcile(store, given["data"])


def _activate(store, given, side, rollback=False):
    from . import registry

    inactive, revision = given.get("to_inactive", False), given.get("revision")
    require(not inactive or revision is None, "choose a revision or --to-inactive")
    require(inactive or revision is not None, "supply the procedure revision")
    return registry.activate(store, given["operation"], revision, given.get("previous"), given["reviewer"],
                             rollback=rollback, to_inactive=inactive)


def _stage(store, given, side):
    from . import registry

    return registry.stage(store, given["data"])


def _workflow_usage(store, given, side):
    from . import workflow_usage

    state = store.snapshot()
    require(policy.resolve(store, state)["harness"], "harness off")
    return workflow_usage.report(store, state, request_id=given.get("request_id"), goal_id=given.get("goal_id"),
                                 cohort=given.get("cohort"), cohort_digest=given.get("cohort_digest"))


def _workflow_feedback(store, given, side):
    from . import workflow_feedback

    return workflow_feedback.run(store, given["goal_id"], given["request_id"], notice_id=given.get("notice_id"),
                                 stage=given.get("stage"), evidence_id=given.get("evidence_id"))


def _capture(store, given, side):
    from . import capture

    return capture.run(store, given.pop("mode"), **given)


def _programs(store, given, side):
    from . import programs

    result = programs.check(store.project)
    return dict(system=result["system"], installed=len(result["programs"]), absent=programs.absent_rows(result),
                path=str(programs.RESULT))


def _recall(store, given, side):
    if version := given.get("operation_version"):
        from . import disclosure

        contract = find("recall")["versioning"]
        reply = disclosure.recall(store, store.snapshot(), operation_version=version,
                                  continuation=given["continuation"], group=given.get("group"),
                                  record=given.get("record"), records=given.get("records"),
                                  detail=given.get("detail"), after=given.get("after"))
        return dict(reply, capability_id=contract["capability_id"],
                    encoding=contract["versions"][version]["encoding"])
    reply = operations.recall_page(store, store.snapshot(), given.get("text"), operation=given.get("operation"), task=given.get("task"),
                                  after=given.get("after"), sources=given.get("source", ()), limit=given.get("limit"),
                                  tool=form(find("recall"), side).get("tool"))
    if settings_file(store.project).exists():
        from . import workspace

        reply["workspace"] = workspace.recalled(store, given.get("text"))
    return reply


def _workspace(store, given, side):
    from . import workspace

    workspace.board_setting(store)
    limit = given.get("limit")
    return workspace.shared(store, given.get("text"), 0 if limit == "all" else limit)


def _project_inventory(store, given, side):
    from . import project_inventory

    given.pop("operation_version", None)
    return project_inventory.read(store, ident=given.pop("id", None), **given)


def _project_impact(store, given, side):
    from . import project_inventory

    given.pop("operation_version", None)
    return project_inventory.impact(store, ident=given.pop("id"), **given)


def _project_inventory_refresh(store, given, side):
    from . import project_inventory

    return project_inventory.refresh(store, given["update_id"])


def _project_graph_trace(store, given, side):
    from . import project_graph_trace

    given.pop("operation_version", None)
    root = given.pop("data" if side == "terminal" else "root")
    return project_graph_trace.trace(store, root=root, **given)


def _project_hook_evidence(store, given, side):
    from . import project_hooks

    given.pop("operation_version", None)
    return project_hooks.read(store, given["event"])


def _project_roadmap(store, given, side):
    from . import project_roadmap

    given.pop("operation_version", None)
    return project_roadmap.read(store, ident=given.pop("id", None), **given)


def _project_roadmap_refresh(store, given, side):
    from . import project_roadmap

    return project_roadmap.refresh(store, given["assertion_digest"])


def _delegate(store, given, side):
    from .delegation import build_return, check_delegation, delegate

    if given.get("build_return"):
        return build_return(store, given["data"])
    return (check_delegation if given.get("check") else delegate)(store, given["data"])


def _procedure(name, *places):
    """Call one function of harness/procedure.py: the inputs `places` by position and the others by name."""
    def run(store, given, side):
        from . import procedure

        given = dict(given)
        if given.get("limit") == "all":
            given["limit"] = None
        if name == "find":
            given["data"] = given.pop("input", None)
            given["record"] = side != "action_service"
        elif name == "catalogue":
            given["session"] = store.session
        return getattr(procedure, name)(store, *(given.pop(place) for place in places), **given)
    return run


RUN = {
    "workflow-usage": _workflow_usage,
    "workflow-feedback": _workflow_feedback,
    "capture": _capture,
    "programs": _programs,
    "control": _control,
    "budget": _budget,
    "reconcile": _reconcile,
    "inspect": _inspect,
    "stage": _stage,
    "decide": _decide,
    "stage-check": lambda store, given, side: operations.stage_check(store, given["data"]),
    "stage-result": lambda store, given, side: operations.stage_result(store, given["data"]),
    "report": _report,
    "plan": _plan,
    "evaluate": _evaluate,
    "route": lambda store, given, side: operations.route(given["role"], given["mode"], store=store, detail=given["detail"]),
    "stage-cad": _procedure("stage_cad", "operation", "manifest"),
    "confirm-vpn": _confirm_vpn,
    "dispatch": _dispatch,
    "activate": _activate,
    "rollback": lambda store, given, side: _activate(store, given, side, rollback=True),
    "prepare": lambda store, given, side: operations.prepare(store, given["operation"], given["data"]),
    "execute": _execute,
    "status": _status,
    "recall": _recall,
    "workspace": _workspace,
    "project-inventory": _project_inventory,
    "project-impact": _project_impact,
    "project-inventory-refresh": _project_inventory_refresh,
    "project-graph-trace": _project_graph_trace,
    "project-hook-evidence": _project_hook_evidence,
    "project-roadmap": _project_roadmap,
    "project-roadmap-refresh": _project_roadmap_refresh,
    "record": lambda store, given, side: operations.record_work(store, given["data"]),
    "delegate": _delegate,
    "cancel": lambda store, given, side: operations.job_action(store, "cancel", given["request_id"]),
    "resume": _resume,
    "recover": lambda store, given, side: operations.job_action(store, "recover", given["request_id"], force=given.get("force", False)),
    "summary": _summary,
    "contract": lambda store, given, side: contract(given.get("name"), store=store),
    "procedure.inspect": _procedure("inspect", "request_id"),
    "procedure.stage": _procedure("stage", "request_id", "data"),
    "procedure.catalogue": _procedure("catalogue"),
    "procedure.show": _procedure("show", "id"),
    "procedure.find": _procedure("find"),
    "procedure.searches": _procedure("searches"),
    "procedure.choose": _procedure("choose", "search", "id"),
}


def call(store, name, given=None, *, side="library"):
    """Check the inputs and run one operation. The present functions check project, session, policy and components.

    The library gives each refusal as ValueError with the reason that the terminal gives.
    """
    row = find(name)
    require(side in SIDES, "unknown interface")
    stated = form(row, side)
    require("absent" not in stated and name in RUN, f"{name} has no form for this interface. {stated.get('absent')}")
    given = inputs(name, given, side)
    try:
        return operations.expose_conflict_notice(incidents.observed(store, name, lambda: RUN[name](store, given, side), given))
    except REFUSALS as error:
        if side != "library":
            raise
        reason = operations.safe_failure(error, operation=given.get("operation"), request_id=given.get("request_id"))["reason"]
        if isinstance(error, ValueError) and str(error).strip() == reason:
            raise
        refusal = ValueError(reason)
        if getattr(error, "open_effects", None):
            refusal.open_effects = error.open_effects
        raise refusal from error

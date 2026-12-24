"""Discover helpers without importing them. Compile approved typed records in the registry."""

import ast
import base64
from collections import deque
import json
import re
from pathlib import Path
import shlex
from urllib.parse import unquote, urlsplit

from . import operations, registry
from .policy import resolve
from .state import digest, encode, require, text

# The isolated worker imports only the frozen evaluator. All resource content is data.
RUNNER = b"""import json
from pathlib import Path
import sys
import resource_model

source = json.loads(Path("record.json").read_bytes())
case = json.loads(Path(sys.argv[1]).read_bytes())
result = resource_model.evaluate(source, case)
if result["outcome"] != "PASS" or result["next_step"] is not None:
    raise ValueError("unresolved typed checks or manual decision")
print(json.dumps(result, allow_nan=False))
"""


def shape(data):
    """Match input types, preserving units and observation frames across requests."""
    if isinstance(data, dict):
        return {
            key: value
            if key in ("unit", "frame", "scope", "datum", "axis", "operation")
            else shape(value)
            for key, value in data.items()
        }
    if isinstance(data, list):
        return [shape(item) for item in data]
    return type(data).__name__


def signature(job):
    return digest(
        [
            job["operation"],
            job["session"],
            job["request"].get("conditions", {}),
            shape(job["request"]["input"]),
        ]
    )


def local_helpers(project, operation):
    """Identify candidate entry points and statically named functions. No module execution."""
    words = set(operations.discovery_terms(operation))
    result, errors = [], []
    if not words:
        return result, errors
    root = project / "scripts"
    for path in sorted(root.glob("*.py")):
        name = path.relative_to(project).as_posix()
        try:
            require(path.resolve() == path and path.is_file(), "indirect helper")
            raw = path.read_bytes()
            tree = ast.parse(raw)
        except (OSError, ValueError, SyntaxError) as exc:
            errors.append(dict(entry=name, reason=str(exc)))
            continue
        concepts = [path.stem]
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                concepts.append(node.name)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
                concepts.extend(
                    k.value
                    for k in node.value.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)
                )
        hits = [
            label
            for label in concepts
            if words <= set(operations.discovery_terms(label))
        ]
        if hits:
            result.append(dict(entry=name, sha256=digest(raw), labels=hits))
    return result, errors


MARKDOWN_LINK = re.compile(r'(?<!!)\[([^\]]+)\]\(<?([^\s)>]+)>?(?:\s+"[^"]*")?\)')


MARKDOWN_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$")
MARKDOWN_STEP = re.compile(r"^\s*\d+[.)]\s+(\S.*)")
PROCEDURE_SECTION = re.compile(
    r"\b(?:procedures?|workflows?|protocols?|work order|stages?\s+\d+)\b", re.I
)


REFERENCE_SECTION = re.compile(r"\b(?:references?|inputs?|sources?|basis)\b", re.I)


def procedure_section(ancestors, procedures=(), references=()):
    for _, title in reversed(ancestors):
        if REFERENCE_SECTION.search(title) or any(operations.has_phrase(title, name) for name in references):
            return False
        if PROCEDURE_SECTION.search(title) or any(operations.has_phrase(title, name) for name in procedures):
            return True
    return False


def reference_item(item):
    label, separator, _ = item.partition(":")
    return bool(
        separator and len(label.split()) <= 5 and REFERENCE_SECTION.search(label)
    )


def markdown_sections(lines):
    headings, slugs, counts = {}, {}, {}
    fenced = set()
    fence = None
    for number, line in enumerate(lines, 1):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            fenced.add(number)
            continue
        if fence:
            fenced.add(number)
            continue
        match = MARKDOWN_HEADING.match(line)
        if match:
            title = match[2]
            slug = re.sub(r"[^\w -]", "", title.casefold()).replace(" ", "-")
            occurrence = counts.get(slug, 0)
            counts[slug] = occurrence + 1
            if occurrence:
                slug = f"{slug}-{occurrence}"
            slugs[slug] = number
            headings[number] = (len(match[1]), title)
    return headings, slugs, fenced


def passage_bounds(fragment, lines, headings, slugs):
    if not fragment:
        return 1, len(lines)
    line_range = re.fullmatch(r"L([1-9]\d*)(?:-L([1-9]\d*))?", fragment)
    if line_range:
        first = int(line_range[1])
        last = int(line_range[2] or first)
        require(first <= last <= len(lines), "line anchor outside document")
        return first, last
    require(fragment in slugs, "Markdown heading anchor unavailable")
    first = slugs[fragment]
    level = headings[first][0]
    following = next(
        (
            number
            for number, (depth, _) in headings.items()
            if number > first and depth <= level
        ),
        len(lines) + 1,
    )
    return first, following - 1


def project_documents(project, retrieval):
    """Read declared Markdown indexes and their local links within the project."""
    indexes = retrieval.get("project_indexes", [])
    if not indexes:
        return [], []
    if project is None:
        return [], [{"reason": "project root unavailable"}]
    root = Path(project).resolve()
    subjects = [retrieval["subject"], *retrieval.get("subject_aliases", [])]
    terms = [retrieval["scope"], *retrieval.get("decision_terms", [])]
    procedures = retrieval.get("procedure_headings", [])
    references = retrieval.get("reference_headings", [])
    for labels in (procedures, references):
        require(isinstance(labels, list) and all(text(label) for label in labels),
                "project headings must be a list of labels")
    pending = deque((root / text(name), None, "") for name in indexes)
    documents, gaps, seen = [], [], set()
    while pending:
        path, origin, fragment = pending.popleft()
        try:
            path = path.resolve()
            require(
                path.is_relative_to(root), "link leaves the authorized project root"
            )
            require(
                path.suffix.lower() == ".md" and path.is_file(),
                "Markdown document unavailable",
            )
            ident = (path, fragment)
            if ident in seen:
                continue
            seen.add(ident)
            raw = path.read_bytes()
            lines = raw.decode("utf-8").splitlines()
            headings, slugs, fenced = markdown_sections(lines)
            first, last = passage_bounds(fragment, lines, headings, slugs)
        except (ValueError, OSError, RuntimeError) as exc:
            gaps.append(
                dict(
                    path=path.relative_to(root).as_posix()
                    if path.is_relative_to(root)
                    else None,
                    index=origin,
                    fragment=fragment,
                    reason=str(exc),
                )
            )
            continue
        name = path.relative_to(root).as_posix()
        passages = []
        ancestors = []
        for number, line in enumerate(lines[:last], 1):
            if number in headings:
                level, title = headings[number]
                while ancestors and ancestors[-1][0] >= level:
                    ancestors.pop()
                ancestors.append((level, title))
            if number < first or number in fenced:
                continue
            locator = f"L{number}"
            context = " ".join(title for _, title in ancestors)
            subject = any(
                operations.has_phrase(f"{name} {context} {line}", token)
                for token in subjects
            )
            passage = MARKDOWN_LINK.sub(lambda match: match[1], line)
            scope = operations.has_phrase(f"{context} {passage}", terms[0])
            decision = any(
                operations.has_phrase(f"{context} {passage}", token)
                for token in terms[1:]
            )
            step = MARKDOWN_STEP.match(passage)
            if (
                subject
                and scope
                and (decision or not terms[1:])
                and procedure_section(ancestors, procedures, references)
                and step
                and not reference_item(step[1])
            ):
                passages.append(dict(locator=locator, finding=line.strip()))
            for _, href in MARKDOWN_LINK.findall(line):
                link = urlsplit(href)
                if (
                    link.scheme
                    or link.netloc
                    or (link.path and not link.path.lower().endswith(".md"))
                    or (not link.path and not link.fragment)
                ):
                    continue
                if origin is None or subject or decision:
                    pending.append((path.parent / unquote(link.path) if link.path else path,
                                    name, unquote(link.fragment)))
        documents.append(
            dict(
                path=name,
                index=origin,
                fragment=fragment,
                sha256=digest(raw),
                passages=passages,
            )
        )
    return documents, gaps


CAD_DESCRIPTOR = "scripts/cad_review_contracts.json"
CAD_OPERATIONS = frozenset(
    {
        "projection",
        "section",
        "dimensions",
        "ifc-section",
        "pairs",
        "sequence",
        "purpose",
        "cuts",
        "fit",
        "step-comparison",
    }
)


class CADReaderGap(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def cad_package(manifest_path):
    path = Path(manifest_path).absolute()
    if not path.is_file():
        raise CADReaderGap(
            "MISSING_DEPENDENCY", "installed CAD package manifest unavailable"
        )
    require(
        path.resolve() == path and path.name == "package-manifest.json",
        "choose a direct installed CAD package manifest",
    )
    raw = path.read_bytes()
    manifest = json.loads(raw)
    require(
        manifest["skill"] == "cad-ocs-engineering" and type(manifest["files"]) is dict,
        "invalid CAD package manifest",
    )

    def read(name):
        relative = registry.relative(name)
        require(
            relative.parts[0] == "scripts",
            "CAD dependency must stay in the installed scripts directory",
        )
        file = path.parent / relative
        pin = manifest["files"].get(name)
        if pin is None or not file.is_file():
            raise CADReaderGap(
                "MISSING_DEPENDENCY", f"missing CAD package dependency: {name}"
            )
        require(file.resolve() == file, f"redirected CAD package dependency: {name}")
        data = file.read_bytes()
        require(
            digest(data) == operations.sha256(pin["sha256"]),
            f"changed CAD package dependency: {name}",
        )
        return data

    descriptor = read(CAD_DESCRIPTOR)
    data = json.loads(descriptor)
    require(
        type(data["schema_version"]) is int and data["schema_version"] == 1,
        "unsupported CAD descriptor version",
    )
    readers = data["readers"]
    require(type(readers) is dict, "expected CAD reader descriptors")
    missing = CAD_OPERATIONS - readers.keys()
    if missing:
        raise CADReaderGap(
            "MISSING_ALGORITHM",
            "missing CAD descriptors: " + ", ".join(sorted(missing)),
        )
    require(readers.keys() == CAD_OPERATIONS, "unknown CAD descriptor")
    for name, row in readers.items():
        require(
            row["operation"] == name
            and row["registry_operation"] == "cad-" + name
            and type(row["revision"]) is int
            and row["revision"] > 0
            and row["runner"] in {"isolated", "project"}
            and row["entry"] == "scripts/cad_review.py",
            f"invalid descriptor for {name}",
        )
        required = row["input"]["required"]
        optional = row["input"]["optional"]
        checks = row["checks"]
        for values in (
            required,
            optional,
            checks,
            row["project_requirements"],
            row["dependencies"],
            row["python_modules"],
        ):
            require(
                type(values) is list
                and all(isinstance(value, str) and value for value in values),
                f"invalid descriptor fields for {name}",
            )
        require(
            bool(checks)
            and not set(required) & set(optional)
            and row["input"]["envelope"] == ["operation", "inputs"]
            and row["output"]["envelope"] == ["operation", "result", "request_sha256"],
            f"invalid input or output contract for {name}",
        )
        dependencies = [row["entry"], *row["dependencies"]]
        require(
            len(set(dependencies)) == len(dependencies),
            f"duplicate CAD dependency for {name}",
        )
        require(
            all(
                name.startswith("scripts/") and registry.relative(name).suffix == ".py"
                for name in dependencies
            ),
            f"invalid CAD dependency for {name}",
        )
        require(
            (row["runner"] == "isolated") == (name in {"projection", "purpose"}),
            f"unexpected runner for {name}",
        )
        if row["runner"] == "isolated":
            require(
                row.get("callable") == "run_isolated" and row.get("cases"),
                f"isolated CAD reader needs review cases: {name}",
            )
    return readers, read, digest(raw), digest(descriptor)


def stage_cad(store, operation, manifest_path):
    readers, read, manifest_digest, descriptor_digest = cad_package(manifest_path)
    name = text(operation).removeprefix("cad-")
    if operation != "cad-" + name or name not in readers:
        raise CADReaderGap(
            "MISSING_ALGORITHM", "unknown CAD registry operation: " + operation
        )
    from . import components
    from .policy import resolve

    state = store.snapshot()
    require(resolve(store, state)["harness"], "harness off")
    components.require_skills(store, state, components.ROUTER)
    components.require_reader(store, state, operation, reviewed=True)
    reader = readers[name]
    dependencies = [reader["entry"], *reader["dependencies"]]
    bundle = {path: read(path) for path in dependencies}
    metadata = dict(
        operation=reader["operation"],
        revision=reader["revision"],
        runner=reader["runner"],
        manifest_sha256=manifest_digest,
        descriptor_sha256=descriptor_digest,
        input=reader["input"],
        output=reader["output"],
        project_requirements=reader["project_requirements"],
        python_modules=reader["python_modules"],
    )
    if reader["runner"] != "isolated":
        return dict(
            operation=operation,
            status="PROJECT_RUNNER_REQUIRED",
            reader=metadata,
            files={key: digest(value) for key, value in bundle.items()},
        )
    wrapper = "scripts/bound_cad_reader.py"
    bundle[wrapper] = (
        "import json, sys\n"
        "from cad_review import run_isolated\n"
        f"print(json.dumps(run_isolated({name!r}, sys.argv[1]), allow_nan=False))\n"
    ).encode()
    contract = dict(
        entry=wrapper,
        dependencies=dependencies,
        owner="CAD reader package",
        role="cad-expert",
        operation=operation,
        term=name,
        conditions={},
        source=f"CAD reader descriptor {name} revision {reader['revision']}",
        checks=reader["checks"],
        cases=reader["cases"],
        cad_reader=metadata,
    )
    receipt = registry.stage(store, contract, bundle=bundle)
    return dict(receipt, operation=operation, status="REVIEW_REQUIRED", reader=metadata)


def verified_cad_reader(manifest_path, name):
    """Check one reader descriptor and every dependency against the installed package."""
    readers, read, _, _ = cad_package(manifest_path)
    row = readers[name]
    for path in [row["entry"], *row["dependencies"]]:
        read(path)
    return row


def cad_availability(store, operation, *, catalogue=None, manifest=None):
    """Distinguish local catalogue coverage and installed reader availability."""
    name = operation.removeprefix("cad-")
    catalogue_status = "MISSING_CATALOGUE"
    registrations = []
    if catalogue:
        try:
            resource = operations.project_file(store, catalogue)
        except (ValueError, OSError):
            pass
        else:
            data = json.loads(resource.read_bytes())
            require(type(data["operations"]) is list, "invalid CAD operation catalogue")
            resources = {
                resource["id"]
                for resource in data.get("resources", [])
                if (
                    resource.get("kind") == "cad-review"
                    and "methods" not in resource
                    or any(
                        method.get("probe") == "cad-review"
                        and method.get("name") == name
                        for method in resource.get("methods", [])
                    )
                )
            }
            registrations = [
                row
                for row in data["operations"]
                if row["name"] == name and row["resource"] in resources
            ]
            if any(row.get("usable") for row in registrations):
                catalogue_status = "AVAILABLE"
            else:
                reasons = {
                    row.get("reader_status", "UNAVAILABLE") for row in registrations
                }
                catalogue_status = (
                    next(iter(reasons))
                    if len(reasons) == 1
                    else ("UNAVAILABLE" if registrations else "UNREGISTERED")
                )
    result = dict(catalogue=catalogue_status, registrations=registrations)
    if name not in CAD_OPERATIONS:
        return dict(result, reader="MISSING_ALGORITHM")
    if manifest is None:
        return dict(result, reader="MISSING_DEPENDENCY")
    try:
        path = operations.project_file(store, manifest)
    except (ValueError, OSError):
        return dict(result, reader="MISSING_DEPENDENCY")
    try:
        row = verified_cad_reader(path, name)
    except CADReaderGap as exc:
        return dict(result, reader=exc.status, reason=str(exc))
    except (ValueError, OSError, TypeError, KeyError) as exc:
        return dict(result, reader="UNAVAILABLE", reason=str(exc))
    return dict(
        result,
        reader="AVAILABLE"
        if row["runner"] == "isolated"
        else "PROJECT_RUNNER_REQUIRED",
    )


def inspect(store, request_id):
    from .capabilities import resolve as resolve_capability

    job = operations.job_action(store, "status", request_id)
    with store.transaction() as state:
        policy = resolve(store, state)
        require(policy["harness"], "harness off")
        matches = [
            r["request_id"]
            for r in state["jobs"].values()
            if signature(r) == signature(job)
        ]
        active = state["active"].get(job["operation"])
        owner = None
        if active:
            _, snapshot = registry.snapshot_for(state, job["operation"], active)
            owner = snapshot["contract"]["role"]
        stage_scope = None
        if job.get("stage_ref"):
            control = operations.stage_operator(store, policy)
            ref = operations.identity(job["stage_ref"])
            _, selected_stage = operations.stage_for(state, control, ref)
            stopped = any(row["record"]["disposition"] == "stop"
                          for row in operations.stage_events(state, ref))
            stage_scope = dict(selected_stage, stage_id=selected_stage["id"], stopped=stopped,
                               constraints=selected_stage.get("constraints", {}))
    cad = None
    if job["operation"].startswith("cad-"):
        options = job["request"]["input"].get("procedure_discovery", {})
        cad = cad_availability(
            store,
            job["operation"],
            catalogue=options.get("catalogue"),
            manifest=options.get("manifest"),
        )
    helpers, errors = local_helpers(store.project, job["operation"])
    original = job["request"]
    resolution = resolve_capability(
        store, job["operation"], input_data=original["input"], conditions=original.get("conditions"),
        input_versions=original["input"].get("input_versions", {}),
        stage=stage_scope, owner=owner, state=state,
    )
    selected = resolution.get("selected") if resolution.get("status") == "PASS" else None
    if (selected and selected.get("kind") == "existing-function"
            and selected.get("id") in {"status", "inventory"}
            and (original["input"] or original.get("conditions") or "output_path" in original
                 or job.get("stage_ref"))):
        reason = "registered read-only entry point does not cover supplied inputs or conditions"
        resolution = dict(resolution, status="UNKNOWN", selected=None, reason=reason,
                          withheld=[*resolution.get("withheld", []),
                                    dict(id=selected["id"], status="UNKNOWN", reason=reason)])
        selected = None
    if selected:
        kind = selected.get("kind")
        next_action = ("reuse verified result" if kind == "verified-result"
                       else "use registered entry point: " + selected["entry_point"]
                       if kind == "existing-function" and selected.get("entry_point")
                       else "use applicable existing procedure" if kind == "parameterized-procedure"
                       else "review selected capability")
    elif stage_scope and stage_scope["stopped"]:
        next_action = "resolve stopped decision stage"
    elif active:
        next_action = "resolve capability applicability before execution"
    else:
        next_action = "review helper" if helpers else "review source"
    return dict(
        operation=job["operation"],
        status=job["status"],
        revision=active,
        matching_requests=matches,
        candidates=helpers,
        errors=errors,
        capability_resolution=resolution,
        cad=cad,
        search=job.get("evidence", {}).get("lookup"),
        relevance=job.get("evidence", {}).get("relevance"),
        coverage=job.get("evidence", {}).get("coverage", []),
        project_gaps=job.get("evidence", {}).get("project_gaps", []),
        catalog_gaps=job.get("evidence", {}).get("catalog_gaps", []),
        gap=job.get("gap"),
        gaps=job.get("knowledge_gaps", []),
        next=next_action,
    )


RECORD_FIELDS = ("goal", "inputs", "outputs", "steps", "references")


def compiled_record(snapshot):
    """Return the knowledge record that the compiler put in a snapshot, or None for another procedure."""
    pin = snapshot["contract"].get("resource_sha256")
    blob = snapshot["files"].get("record.json")
    if pin is None or blob is None:
        return None
    raw = base64.b64decode(blob)
    return json.loads(raw) if digest(raw) == pin else None


def describe_record(source):
    """Return the definition fields that a compiled knowledge record states."""
    calculation = source.get("calculation")
    calculated = calculation and calculation["output"]
    inputs = {"scope": dict(name="scope", type="text", required=True)}

    def add(field, kind, unit):
        if field != calculated:
            row = dict(name="facts." + field, type=kind, required=True)
            inputs.setdefault(row["name"], dict(row, unit=unit) if unit is not None else row)

    for row in calculation["inputs"] if calculation else ():
        add(row["field"], "number", row.get("unit"))
    for check in source.get("checks", []):
        names = [check["field"]]
        if check["op"] in ("eq_field", "abs_diff_le"):
            names.append(check["value"])
        if check["op"] == "abs_diff_le":
            names.append(check["limit_field"])
        for name in names:
            add(name, check["type"], check.get("unit"))
    outputs = [dict(name="outcome", type="text")]
    if calculation:
        outputs.append(dict(name="calculation.value", type="number", unit=calculation["unit"]))
    citation = source["citation"]
    result = dict(
        goal=source["goal"], inputs=list(inputs.values()), outputs=outputs,
        references=[dict(id=citation["statement_id"], revision=citation["edition_id"], locator=citation["locator"])],
    )
    if source.get("prerequisites"):
        result["prerequisites"] = [source["prerequisites"]]
    if source.get("steps"):
        result["steps"] = [{key: value for key, value in step.items() if value is not None}
                           for step in source["steps"]]
    return result


def missing_fields(fields):
    """Name each path that nothing states. An empty list or object is a statement."""
    absent = [name for name, value in fields.items() if value is None]
    for group in ("inputs", "outputs"):
        for row in fields[group] or ():
            if "type" not in row:
                absent.append(f"{group}.{row['name']}.type")
            elif row["type"] == "number" and "unit" not in row:
                absent.append(f"{group}.{row['name']}.unit")
    for index, row in enumerate(fields["references"] or ()):
        absent.extend(f"references[{index}].{key}" for key in ("revision", "locator") if key not in row)
    if fields["interface"] is not None and "supports" not in fields["interface"]:
        absent.append("interface.supports")
    return absent


def statement(snapshot):
    """Return the stated fields of a stored procedure, the origin of each field, the absent paths and each defect."""
    contract = snapshot["contract"]
    defects, valid = [], {}
    stated = contract.get("definition", {})
    try:
        registry.definition(contract)
        valid = stated
    except ValueError as error:
        defects.append(str(error))
        for name, value in stated.items() if type(stated) is dict else ():
            try:
                registry.definition(dict(definition={name: value}))
            except ValueError:
                continue
            valid[name] = value
    source = compiled_record(snapshot)
    known = describe_record(source) if source else {}
    calculation = contract.get("calculation")
    own = dict(
        owner=contract.get("owner"), role=contract.get("role"), conditions=contract.get("conditions"),
        checks=contract.get("checks"), limits=contract.get("limits"),
        references=[dict(id=contract["source"])] if contract.get("source") else None,
        method=calculation.get("formula") if type(calculation) is dict else None,
    )
    fields, origin = {}, {}
    for name in ("owner", "role", "conditions", "checks", "limits", *registry.DEFINITION):
        fields[name] = None
        for where, values in (("definition", valid), ("record", known), ("contract", own)):
            if values.get(name) is not None:
                fields[name], origin[name] = values[name], where
                break
    for name in ("inputs", "outputs"):
        if fields[name] is not None:
            fields[name] = [dict(row, required=row.get("required", True)) if name == "inputs" else row
                            for row in fields[name]]
    return dict(fields=fields, stated_in=origin, absent=missing_fields(fields), defects=defects)


def describe(store, state, revision, snapshot):
    """Describe one stored revision. A defect of this revision stays in its own record."""
    from .capabilities import EXPECTED_ERRORS, require_procedure_skills

    actual = digest(snapshot)
    snapshot = snapshot if type(snapshot) is dict else {}
    contract = snapshot.get("contract")
    contract = contract if type(contract) is dict else {}
    operation = contract.get("operation")
    active = state["active"].get(operation) == revision if isinstance(operation, str) else False
    problems = []
    if actual != revision:
        problems.append("changed procedure manifest")
    if revision in state["quarantine"]:
        problems.append("quarantined revision")
    try:
        found = statement(snapshot)
    except (*EXPECTED_ERRORS, AttributeError) as error:
        found = dict(fields=dict.fromkeys(("owner", "role", "conditions", "checks", "limits", *registry.DEFINITION)),
                     stated_in={}, defects=[f"unreadable contract: {error}"])
        found["absent"] = missing_fields(found["fields"])
    problems.extend(found["defects"])
    if snapshot.get("host") != registry.host():
        problems.append("host changed. Stage and check this procedure again")
    try:
        require(resolve(store, state)["harness"], "harness off")
        require_procedure_skills(store, state, contract)
    except EXPECTED_ERRORS as error:
        problems.append(str(error))
    executable = not problems
    if not active:
        problems.append("inactive. Activate this revision before a run")
    try:
        files = {name: digest(base64.b64decode(blob)) for name, blob in snapshot["files"].items()}
    except (*EXPECTED_ERRORS, AttributeError):
        files = None
    result = dict(
        kind="procedure", id=operation, operation=operation, revision=revision, digest=actual,
        **found["fields"], stated_in=found["stated_in"], absent=found["absent"],
        binding=dict(entry=contract.get("entry"), files=files, host=snapshot.get("host")),
        availability=dict(stored=True, active=active, executable=executable, applicable="not assessed",
                          reason=". ".join(problems) or "active and executable"),
    )
    if contract.get("require_input"):
        result["require_input"] = contract["require_input"]
    return result


def describe_capability(entry, access):
    """Describe one registered capability from its own declaration."""
    fields = dict.fromkeys(("owner", "role", "conditions", "checks", "limits", *registry.DEFINITION))
    fields.update(
        owner=entry["owner_profile"], role=entry["owner_profile"], conditions=entry["constraints"],
        checks=entry["checks"], goal=entry["trigger"],
        inputs=[dict(name=name) for name in entry["inputs"]], outputs=[dict(name=name) for name in entry["outputs"]],
        prerequisites=[*(f"capability {name}" for name in entry["prerequisites"]),
                       *(f"component {name}" for name in entry["components"]),
                       *(f"evidence {name}" for name in entry["evidence"])],
    )
    return dict(
        kind="capability", id=entry["id"], operation=entry["operation"], revision=entry["revision"],
        digest=digest(entry), **fields,
        stated_in={name: "capability" for name, value in fields.items() if value is not None},
        absent=missing_fields(fields),
        binding=dict(entry_point=entry["entry_point"], access=entry["constraints"]["access"]),
        availability=dict(stored=True, active=True, executable=access["available"], applicable="not assessed",
                          reason=access["reason"]),
    )


def described(store, *, operation=None, ident=None):
    """Describe each stored revision and each capability of one operation, of one ID, or of the project."""
    from . import capabilities

    state = store.snapshot()

    def named(snapshot):
        contract = snapshot.get("contract") if type(snapshot) is dict else None
        return contract.get("operation") if type(contract) is dict else None

    wanted = operation if operation is not None else ident
    result = [describe(store, state, revision, snapshot) for revision, snapshot in state["stages"].items()
              if wanted is None or named(snapshot) == wanted]
    entries = capabilities.load()
    access = capabilities.availability(store, state, entries)
    result.extend(describe_capability(entry, access[key]) for key, entry in entries.items()
                  if (operation is None or entry["operation"] == operation) and (ident is None or key == ident))
    return sorted(result, key=lambda row: (row["kind"] != "procedure", str(row["id"]), str(row["revision"])))


ROW_FIELDS = ("kind", "id", "operation", "revision", "digest", "owner", "goal", "interface", "availability", "absent")


def catalogue(store, operation=None, *, limit=None, after=None, session=None):
    """List the stored procedures and the registered capabilities. Without a limit the reply holds every row."""
    require(limit is None or limit > 0, "--limit: expected a positive integer")
    rows = [{name: row[name] for name in ROW_FIELDS} for row in described(store, operation=operation)]
    revision = digest(rows)
    command = ["eng_sk_procedure", *(["--session", session] if session else []), "catalogue",
               *([operation] if operation is not None else [])]
    start = 0
    if after is not None:
        cursor = re.fullmatch(r"([0-9a-f]{64}):([0-9]+)", after)
        require(cursor, "--after: expected the cursor of an earlier reply")
        require(cursor[1] == revision, f"the catalogue changed from revision {cursor[1]} to revision {revision}. "
                                       f"Start again with: {shlex.join(command)}")
        start = int(cursor[2])
        require(start <= len(rows), "--after: the cursor is outside the catalogue")
    end = len(rows) if limit is None else min(start + limit, len(rows))
    following = None
    if end < len(rows):
        following = shlex.join([*command, "--limit", str(limit), "--after", f"{revision}:{end}"])
    return dict(status="PARTIAL" if following else "COMPLETE", total=len(rows), revision=revision,
                procedures=rows[start:end], next=following)


def show(store, ident, *, revision=None, kind=None):
    """Return the complete record of one procedure revision or one capability."""
    rows = [row for row in described(store, ident=ident) if kind in (None, row["kind"])]
    require(rows, f"unknown {kind or 'procedure or capability'} {ident}. List the IDs with: eng_sk_procedure catalogue")
    kinds = sorted({row["kind"] for row in rows})
    require(len(kinds) == 1, f"{ident} names a capability and a procedure. Add --kind capability or --kind procedure")
    known = ", ".join(str(row["revision"]) for row in rows)
    if revision is not None:
        rows = [row for row in rows if str(row["revision"]) == revision]
        require(rows, f"unknown revision {revision} of {ident}. Stored revisions: {known}")
    elif len(rows) > 1:
        rows = [row for row in rows if row["availability"]["active"]]
        require(rows, f"{ident} has no active revision. Add --revision with one of: {known}")
    return rows[0]


def stage(store, request_id, spec):
    """Turn a blocked input and an operator's explicit fixture into an inactive revision."""
    job = operations.job_action(store, "status", request_id)
    require(job["status"] == "BLOCKED", "use a blocked request")
    view = inspect(store, request_id)
    require(
        not view["revision"], "reuse the active operation or stage an explicit revision"
    )
    require(not view["errors"], "resolve the incomplete helper inventory first")
    selected = view["capability_resolution"].get("selected")
    if view["capability_resolution"].get("status") == "PASS" and selected:
        require(selected.get("kind") not in {
            "verified-result", "existing-function", "parameterized-procedure",
        }, f"reuse applicable capability {selected.get('id', selected.get('operation'))}")
    require(
        not spec.keys()
        - {
            "owner",
            "role",
            "expected",
            "additional_cases",
            "resource",
            "helper",
            "decision",
            "conditions",
            "definition",
        },
        "unexpected development input",
    )
    request = job["request"]
    require(
        encode(request.get("conditions", {})) == encode(spec["conditions"]),
        "confirm the original conditions",
    )
    require(
        type(spec["expected"]) is dict and spec["expected"], "supply expected fields"
    )
    require(("resource" in spec) != ("helper" in spec), "choose one implementation")
    operations.route(text(spec["role"]), "local-retrieval", store=store)
    contract = dict(
        owner=text(spec["owner"]),
        operation=job["operation"],
        role=spec["role"],
        conditions=spec["conditions"],
        term=job["operation"].replace("-", " "),
        checks=list(spec["expected"]),
        decision=text(spec["decision"]),
        cases=[
            dict(input=request["input"], expected=spec["expected"]),
            *spec.get("additional_cases", []),
        ],
    )
    if "definition" in spec:
        contract["definition"] = spec["definition"]
        stated = registry.definition(contract)
        for name in RECORD_FIELDS if "resource" in spec else ():
            require(name not in stated, f"definition.{name}: the compiled record states this field")
    if "resource" in spec:
        pin = spec["resource"]
        require(
            set(pin) == {"kb", "id", "rev", "snapshot", "scope"},
            "incomplete resource pin",
        )
        for key in ("kb", "id", "snapshot", "scope"):
            text(pin[key])
        require(type(pin["rev"]) is int and pin["rev"] > 0, "invalid resource revision")
        require(
            all(c["input"]["scope"] == pin["scope"] for c in contract["cases"]),
            "input scope differs from the resource scope",
        )
        lookup = operations.evaluate_resource(store, pin, request["input"])
        evidence = lookup["evidence"]
        require(lookup["applicable"], "resource unavailable or inapplicable")
        source = evidence["resource"]
        require(
            not source.get("rule") and not evidence["evaluation"].get("next_step"),
            "retain manual decisions or use the rule-proof evaluator",
        )
        require(source.get("checks") or source.get("calculation"), "no typed procedure")
        citation = source["citation"]
        contract.update(
            entry="run.py",
            dependencies=["record.json", "resource_model.py", "units.py"],
            source=" / ".join(
                text(citation[k]) for k in ("statement_id", "edition_id", "locator")
            ),
            resource=pin,
            aliases=[pin["kb"]],
            term=pin["scope"],
            resource_sha256=digest(source),
            require_input={"scope": pin["scope"]},
            limits=source.get("exceptions") or citation.get("limits"),
        )
        bundle = {
            "run.py": RUNNER,
            "record.json": encode(source),
            **{
                name: (operations.ROOT / "kb" / name).read_bytes()
                for name in ("resource_model.py", "units.py")
            },
        }
    else:
        helper = spec["helper"]
        require(
            set(helper) == {"entry", "files", "source", "require_input"},
            "incomplete helper pin",
        )
        entry = helper["entry"]
        require(entry in helper["files"], "pin the entry point")
        bundle = {}
        for name, sha in helper["files"].items():
            path = store.project / registry.relative(name)
            require(
                path.resolve() == path and path.is_file(), "missing or indirect helper"
            )
            raw = path.read_bytes()
            require(digest(raw) == sha, f"changed helper {name}")
            bundle[name] = raw
        for key, value in helper["require_input"].items():
            require(
                all(
                    encode(registry.field(case["input"], key)) == encode(value)
                    for case in contract["cases"]
                ),
                "inapplicable helper",
            )
        require(
            job.get("evidence", {}).get("search") is not None,
            "restore catalogue access",
        )
        contract.update(
            entry=entry,
            dependencies=sorted(set(bundle) - {entry}),
            source=text(helper["source"]),
            require_input=helper["require_input"],
        )
    receipt = registry.stage(store, contract, bundle=bundle)
    return dict(
        receipt,
        operation=job["operation"],
        source=contract["source"],
        status="REVIEW_REQUIRED",
        matching_requests=view["matching_requests"],
        candidates=view["candidates"],
        decision=contract["decision"],
    )

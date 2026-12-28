"""Discover helpers without importing them. Compile approved typed records in the registry."""

import ast
import base64
from collections import deque
import json
import re
from pathlib import Path
import shlex
import time
import unicodedata
from urllib.parse import unquote, urlsplit

from . import operations, registry
from .policy import resolve
from .state import FUNCTION_WORDS, GENERIC_WORDS, PassageMatch, digest, encode, names_object, object_terms, printable, require, session_option, text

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
    r"\b(?:procedures?|workflows?|protocols?|work order|stages?\s+\d+|steps|instructions?|modes? operatoires?)\b", re.I
)


REFERENCE_SECTION = re.compile(r"\b(?:references?|inputs?|sources?|basis)\b", re.I)


def procedure_section(ancestors, procedures=(), references=()):
    """(kind, title, line) of the nearest heading that names a procedure, a reference or both. The kind is None without one.

    The labels of the project decide first. The words count with and without accents."""
    for _, title, line in reversed(ancestors):
        if any(operations.has_phrase(title, name) for name in references):
            return "project reference", title, line
        if any(operations.has_phrase(title, name) for name in procedures):
            return "procedure", title, line
        plain = "".join(char for char in unicodedata.normalize("NFD", title) if not unicodedata.combining(char))
        reference, steps = REFERENCE_SECTION.search(plain), PROCEDURE_SECTION.search(plain)
        if reference or steps:
            return "both" if reference and steps else "procedure" if steps else "reference", title, line
    return None, *(ancestors[-1][1:] if ancestors else ("", 1))


SECTION_NOTICES = {
    "both": "The heading names a procedure and a reference. The search reads its numbered lines as steps.",
    "reference": "The heading names a reference. The search gives none of its numbered lines as a step.",
    None: "No heading names a procedure. The search gives none of the numbered lines as a step.",
}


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
    """Read declared Markdown indexes and their local links within the project.

    A document gets the list `notices` when a heading leaves open what its numbered lines are, or when the search did
    not read a linked page."""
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
    pending = deque((root / text(name, strict=True), None, "") for name in indexes)
    documents, gaps, seen, unread = [], [], set(), []
    previous = None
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
            info = path.stat()
            revision = (path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if revision != previous:
                previous = None
                raw = path.read_bytes()
                lines = raw.decode("utf-8").splitlines()
                headings, slugs, fenced = markdown_sections(lines)
                source_digest = digest(raw)
                previous = revision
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
        passages, notices, skipped = [], {}, {}
        ancestors = []
        for number, line in enumerate(lines[:last], 1):
            if number in headings:
                level, title = headings[number]
                while ancestors and ancestors[-1][0] >= level:
                    ancestors.pop()
                ancestors.append((level, title, number))
            if number < first or number in fenced:
                continue
            locator = f"L{number}"
            context = " ".join(title for _, title, _ in ancestors)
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
                and step
                and not reference_item(step[1])
            ):
                kind, title, start = procedure_section(ancestors, procedures, references)
                if kind in ("procedure", "both"):
                    passages.append(dict(locator=locator, finding=line.strip()))
                if kind in SECTION_NOTICES:
                    notices.setdefault(start, dict(locator=f"L{start}", heading=title, reason=SECTION_NOTICES[kind],
                                                   lines=[]))["lines"].append(locator)
            for _, href in MARKDOWN_LINK.findall(line):
                link = urlsplit(href)
                if (
                    link.scheme
                    or link.netloc
                    or (link.path and not link.path.lower().endswith(".md"))
                    or (not link.path and not link.fragment)
                ):
                    continue
                target = path.parent / unquote(link.path) if link.path else path
                if origin is None or subject or decision:
                    pending.append((target, name, unquote(link.fragment)))
                else:
                    skipped.setdefault(href, (target, locator))
        documents.append(
            dict(
                path=name,
                index=origin,
                fragment=fragment,
                sha256=source_digest,
                passages=passages,
            )
        )
        unread.append((notices, skipped))
    read = {path for path, _ in seen}

    def was_read(target):
        try:
            return target.resolve() in read
        except (ValueError, OSError, RuntimeError):
            return False

    for document, (notices, skipped) in zip(documents, unread):
        rows = list(notices.values())
        for href, (target, locator) in skipped.items():
            if not was_read(target):
                rows.append(dict(locator=locator, link=href, reason=(
                    "The line names no word of the subject or of the decision. The search did not read the linked page.")))
        if rows:
            document["notices"] = rows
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
    name = text(operation, strict=True).removeprefix("cad-")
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
    steps = operations.job_steps(store, state, job)
    helpers, errors = local_helpers(store.project, job["operation"])
    original = job["request"]
    procedures = [row for row in candidates(store, state, search_request(
        job["operation"], original.get("conditions"), original["input"])) if row["match"]]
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
    elif any(row["kind"] == "procedure" for row in procedures):
        next_action = "review the stored procedures"
    else:
        next_action = "review helper" if helpers else "review source"
    return dict(
        operation=job["operation"],
        status=job["status"],
        revision=active,
        matching_requests=matches,
        candidates=helpers,
        procedures=procedures,
        errors=errors,
        capability_resolution=resolution,
        cad=cad,
        search=job.get("evidence", {}).get("lookup"),
        relevance=job.get("evidence", {}).get("relevance"),
        coverage=job.get("evidence", {}).get("coverage", []),
        project_gaps=job.get("evidence", {}).get("project_gaps", []),
        project_notices=[dict(notice, path=document["path"])
                         for document in job.get("evidence", {}).get("project_documents", [])
                         for notice in document.get("notices", [])],
        catalog_gaps=job.get("evidence", {}).get("catalog_gaps", []),
        gap=job.get("gap"),
        gaps=job.get("knowledge_gaps", []),
        next=next_action,
        **({"steps": steps} if steps else {}),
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
    return dict(fields=fields, stated_in=origin, absent=missing_fields(fields), defects=defects)


def describe(store, state, revision, snapshot):
    """Describe one stored revision and list its defects. A defect of this revision stays in its own record."""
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
    conditions = found["fields"]["conditions"]
    if type(conditions) is not dict:
        problems.append("procedure conditions are not declared")
    elif any(value is None for value in conditions.values()):
        problems.append("open procedure conditions: " + ", ".join(name for name, value in conditions.items() if value is None))
    if snapshot.get("host") != registry.host():
        problems.append("host changed. Stage and check this procedure again")
    own = list(problems)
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
    return result, own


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


def described(store, *, operation=None, ident=None, state=None):
    """Describe each stored revision and each capability of one operation, of one ID, or of the project.

    Each row stands with the defects of its stored revision, without the policy and the components.
    """
    from . import capabilities

    state = store.snapshot() if state is None else state

    def named(snapshot):
        contract = snapshot.get("contract") if type(snapshot) is dict else None
        return contract.get("operation") if type(contract) is dict else None

    wanted = operation if operation is not None else ident
    result = [describe(store, state, revision, snapshot) for revision, snapshot in state["stages"].items()
              if wanted is None or named(snapshot) == wanted]
    entries = capabilities.load()
    access = capabilities.availability(store, state, entries)
    result.extend((describe_capability(entry, access[key]), []) for key, entry in entries.items()
                  if (operation is None or entry["operation"] == operation) and (ident is None or key == ident))
    return sorted(result, key=lambda pair: (pair[0]["kind"] != "procedure", str(pair[0]["id"]), str(pair[0]["revision"])))


ROW_FIELDS = ("kind", "id", "operation", "revision", "digest", "owner", "goal", "interface", "availability", "absent")


def catalogue_rows(pairs):
    rows = [{name: row[name] for name in ROW_FIELDS} for row, _ in pairs]
    return rows, digest(rows)


def command_line(session, *words):
    return ["eng_sk_procedure", *session_option(session), *words]


def page(count, revision, command, limit, after, *, option="--after", listed="the catalogue"):
    """Return the first and the last place of one page, and the way to the next page or None.

    `command` holds the words of the terminal command, or the name of a tool that takes the same inputs again.
    """
    tool = command if isinstance(command, str) else None
    require(limit is None or limit > 0, "--limit: expected a positive integer")
    start = 0
    if after is not None:
        cursor = re.fullmatch(r"([0-9a-f]{64}):([0-9]+)", after)
        require(cursor, f"{option}: expected the cursor of an earlier reply")
        # The action service shows no digest in a refusal.
        require(cursor[1] == revision, f"{listed} changed after the earlier page. Start again with: {tool} without the cursor" if tool else
                f"{listed} changed from revision {cursor[1]} to revision {revision}. Start again with: {shlex.join(command)}")
        start = int(cursor[2])
        require(start <= count, f"{option}: the cursor is outside {listed}")
    end = count if limit is None else min(start + limit, count)
    following = None
    if end < count:
        cursor = f"{revision}:{end}"
        following = (operations.next_call(tool, limit=limit, **{option.removeprefix("--").replace("-", "_"): cursor}) if tool
                     else shlex.join([*command, "--limit", str(limit), option, cursor]))
    return start, end, following


def catalogue(store, operation=None, *, limit=None, after=None, session=None):
    """List the stored procedures and the registered capabilities. Without a limit the reply holds every row."""
    rows, revision = catalogue_rows(described(store, operation=operation))
    command = command_line(session, "catalogue", *([operation] if operation is not None else []))
    start, end, following = page(len(rows), revision, command, limit, after)
    return dict(status="PARTIAL" if following else "COMPLETE", total=len(rows), revision=revision,
                procedures=rows[start:end], next=following)


def show(store, ident, *, revision=None, kind=None):
    """Return the complete record of one procedure revision or one capability."""
    rows = [row for row, _ in described(store, ident=ident) if kind in (None, row["kind"])]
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


PAGE = 1000  # The default page of `find`.
SEARCH_FIELDS = ("goal", "conditions", "input", "answers")
STATES = ("applies", "open", "not_judged", "excluded")


def search_request(goal, conditions=None, data=None, answers=None):
    """Return the checked request of a search. The answers keep their form until the candidates are known."""
    require(isinstance(goal, str) and goal.strip(), "goal: expected text")
    for name, value in (("conditions", conditions), ("input", data)):
        require(value is None or type(value) is dict, f"{name}: expected an object")
    return dict(goal=goal.strip(), conditions=conditions or {}, input=data or {}, answers=[] if answers is None else answers)


def equality(name, value):
    """Write one condition. A text that reads as another JSON value stays in quotation marks."""
    if isinstance(value, str):
        try:
            json.loads(value)
        except ValueError:
            if value == value.strip() and printable(value) and value:
                return f"{name} = {value}"
    return f"{name} = {json.dumps(value, ensure_ascii=False, sort_keys=True)}"


def protocol_conditions(row):
    """Return each authored prerequisite or selection condition, in declaration order."""
    return [*(row.get("prerequisites") or ()), *(row.get("selection") or ())]


def stated_conditions(row, request):
    """Return {condition: (verdict, evidence)} of one described procedure or capability, and its missing inputs.

    The verdict is None when the request does not decide the condition. Two conditions can have the same text. Then a
    false verdict stands before an open one, and an open one before a true one.
    """
    result, missing = {}, []
    inputs = row.get("inputs") or []
    if row["kind"] == "capability":
        names = [f"input {item['name']}" for item in inputs if item["name"] != "project-state"]
        names += [text for text in row["prerequisites"] or () if text.startswith("evidence ")]
        return dict.fromkeys(names, (None, None)), missing
    given = {name: value for name, value in request.get("conditions", {}).items() if value is not None}
    data = request.get("input", {})

    def record(condition, verdict, evidence):
        earlier = result.get(condition, (True, None))[0]
        if condition not in result or verdict is False or verdict is None and earlier:
            result[condition] = verdict, evidence

    def compare(label, expected, present, value):
        same = encode(value) == encode(expected) if present else None
        record(equality(label, expected), same, f"the request gives {equality(label, value)}" if present else None)

    own = row["conditions"]
    if type(own) is not dict:
        record("procedure conditions are declared", None, None)
        own = {}
    for name, expected in own.items():
        compare(name, expected, name in given, given.get(name))
    needed = row.get("require_input")
    for path, expected in needed.items() if type(needed) is dict else ():
        parent, name = registry.locate(data, path)
        value = parent and parent[name]
        compare(f"input {path}", expected, value is not None, value)
    for name in given if own and row["kind"] != "resource-method" else ():
        if name not in own:
            record(f"{row['id']} holds for {equality(name, given[name])}", None, None)
    limits = row.get("limits")
    for item in [*protocol_conditions(row),
                 *(limits if type(limits) is list else [] if limits is None else [limits])]:
        item = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False, sort_keys=True)
        if item.strip():
            result.setdefault(item, (None, None))
    for item in inputs:
        if "type" not in item:
            continue
        parent, name = registry.locate(data, item["name"])
        if parent is None and not item.get("required", True):
            continue
        problem = registry.reading(item, parent and parent[name])[1]
        if problem and problem[1] == "missing":
            missing.append(item["name"])
        elif problem:
            record(f"input {item['name']}", False, problem[0])
    return result, missing


def applicability(stated, answers=(), *, matched=True, strict=False):
    """Judge the conditions with the request and the answers. The position of a candidate has no part in it."""
    answers = dict(answers)
    result = dict(met=[], differs=[], unknown=[])
    for condition, (verdict, evidence) in stated.items():
        answer = answers.get(condition, {})
        said = answer.get("answer")
        if verdict is None and type(said) is bool:
            verdict, evidence = said, answer["evidence"]
        elif strict and type(said) is bool:
            require(said is verdict, f"{condition}: the answer differs from the value of the request")
        if verdict is None:
            question = answer.get("question") or f"Does this task meet the condition: {condition}"
            result["unknown"].append(dict(condition=condition, question=question))
        else:
            result["met" if verdict else "differs"].append(dict(condition=condition, evidence=evidence))
    state = ("excluded" if result["differs"] else "open" if result["unknown"] else "applies" if matched else "not_judged")
    return dict(state=state, **result)


def read_answers(answers, known):
    """Check the answers with the rule search. The exact text of a condition is its identity."""
    from . import operations  # noqa: F401  This import gives the path of kb.
    import rule_search

    for row in answers if type(answers) is list else ():
        name = row.get("condition") if type(row) is dict else None
        require(not isinstance(name, str) or not name.strip() or name in known,
                f"no candidate has the condition {name}")
    found = rule_search.read_answers(answers, [dict(condition=name, condition_id=name) for name in known])
    return {name: {key: value for key, value in row.items() if key != "state"} for name, row in found.items()}


def goal_matcher(goal):
    """Return a function that gives the match of a goal with one described row, or None. A smaller rank stands first.

    A restriction beside another clause names no subject. A goal that holds only a restriction or a stop order, such
    as "Avoid cavitation at a pump inlet", is its own subject.
    """
    clauses, _, subjects = operations.request_names(goal)
    clauses = clauses if subjects is None else subjects
    ask = PassageMatch(clauses if names_object(clauses, FUNCTION_WORDS | GENERIC_WORDS) else [goal])

    def agrees(term):
        words, close = ask.request.agree(term)
        return term.text not in FUNCTION_WORDS | GENERIC_WORDS and (
            words & ask.words and not close
            or term.script != "word" and any(term.text in run or run in term.text for run in ask.runs if len(run) > 1))

    def match(row, names):
        ident = str(row["id"])
        exact = ident, row["operation"], f"{ident}@{row['revision']}"
        if goal in exact or row["kind"] == "procedure" and goal == row["revision"]:
            return dict(rank=-1, reason="exact reference", terms=[goal])
        found = min(filter(None, map(ask, names)), key=lambda found: found["rank"], default=None)
        if found:
            return found
        # `candidate` finds runs of a script without spaces. A similar spelling alone gives no match here.
        shared = list(dict.fromkeys(term.text for name in names if ask.candidate(name) for term in object_terms(name)
                                    if not term.number and len(term.text) > 1 and agrees(term)))
        return dict(rank=9, reason="shared words: " + ", ".join(shared), terms=shared) if shared else None

    return match


def reference(row):
    return {name: row[name] for name in ("kind", "id", "revision", "digest")}


def candidate_base(store, state):
    """Return each described row with its names, availability and authority. No part depends on a request."""
    from . import capabilities, components

    policy = resolve(store, state)
    require(policy["harness"], "harness off")
    pairs = described(store, state=state)
    entries = capabilities.load()
    installed = capabilities.availability(store, state, entries, permission=False)
    refused, gaps = capabilities.refusals(store, state, entries), {}
    result = []
    for row, defects in pairs:
        term, problems, active = None, list(defects), row["availability"]["active"]
        if row["kind"] == "capability":
            problems += [] if installed[row["id"]]["available"] else [installed[row["id"]]["reason"]]
            refusal = refused[row["id"]]
        else:
            refusal = None if "local" in policy["locations"] else "local operation disallowed by policy"
            try:
                contract = state["stages"][row["revision"]]["contract"]
                term, needed = contract.get("term"), capabilities.procedure_skills(contract)
            except (ValueError, KeyError, TypeError, AttributeError):
                needed = capabilities.ROUTED_COMPONENTS, ()
            if needed not in gaps:
                gaps[needed] = components.skill_gaps(store, state, needed[0], trusted=needed[1])
            disabled, missing = gaps[needed]
            refusal = ". ".join(filter(None, (refusal, disabled))) or None
            problems += [missing] if missing else []
            problems += [] if active else ["inactive. Activate this revision before a run"]
        names = [row["id"], row["operation"], term, row["goal"], row["subject"], row["method"],
                 *(item["name"] for item in row["outputs"] or ())]
        result.append(dict(
            row=row, key=digest(reference(row)), names=list(dict.fromkeys(name for name in names if isinstance(name, str))),
            availability=dict(active=active, available=not problems, reason=". ".join(problems) or "active and installed"),
            authority=dict(state="REFUSED" if refusal else "PERMITTED",
                           reason=refusal or "the policy of the project permits its components")))
    return result, catalogue_rows(pairs)[1]


def candidates(store, state, request, *, strict=False, base=None, known=None, keep_applicable_answers=False):
    """Assess every stored revision and capability for one request, in the reading order. It writes nothing.

    `known` holds the earlier match of each judged candidate, or None. Then the result holds the matched candidates
    only, without an order.
    """
    from . import operations  # noqa: F401
    import rule_search

    base = candidate_base(store, state)[0] if base is None else base
    find, found = goal_matcher(request["goal"]), []
    for item in base:
        judged = known is not None and item["key"] in known
        if item["row"]["kind"] == "resource-method":
            found.append(dict(rank=-2, reason="exact owner method binding", terms=[request["goal"]]))
        else:
            found.append(known[item["key"]] if judged else find(item["row"], item["names"]))
    order = range(len(base))
    if known is None:
        scores = rule_search.word_scores([dict(condition=item["row"]["goal"] or "", action=" ".join(item["names"]))
                                          for item in base], [request["goal"]])[0]
        # The base stands in the order of the kind, the ID and the revision.
        order = sorted(order, key=lambda number: (found[number]["rank"] if found[number] else 10, -scores[number], number))
    else:
        order = [number for number in order if found[number]]
    stated = {number: stated_conditions(base[number]["row"], request) for number in order}
    texts = {text for conditions, _ in stated.values() for text in conditions}
    answers = request["answers"]
    if not strict or keep_applicable_answers:
        answers = [row for row in answers if row["condition"] in texts]
    answers = read_answers(answers, texts)
    result = []
    for position, number in enumerate(order, 1):
        item, match = base[number], found[number]
        row, (conditions, missing) = item["row"], stated[number]
        result.append(dict(
            position=position, **reference(row), operation=row["operation"], goal=row["goal"], conditions=row["conditions"],
            match=match and {name: match[name] for name in ("reason", "terms")},
            applicability=applicability(conditions, answers, matched=bool(match), strict=strict),
            missing_inputs=missing, absent=row["absent"],
            availability=item["availability"], authority=item["authority"],
            **({"method": row["method"]} if row["kind"] == "resource-method" else {})))
    return result


def obstacle(row, *, judged=False):
    """Return the reason why a candidate is not usable, or None. With judged=True the owner stated why the goal fits."""
    reasons = []
    if not row["availability"]["available"]:
        reasons.append(row["availability"]["reason"])
    if row["authority"]["state"] != "PERMITTED":
        reasons.append(row["authority"]["reason"])
    found = row["applicability"]
    reasons += [f"false condition: {item['condition']}: {item['evidence']}" for item in found["differs"]]
    reasons += [f"open condition: {item['condition']}" for item in found["unknown"]]
    if not judged and not row["match"]:
        reasons.append("no word of the goal agrees")
    return ". ".join(reasons) or None


def partial_matches(store, state, goal, base, rows):
    """Return each step of a stored procedure that agrees with the goal, with its stored results. A match permits no run."""
    find, found = goal_matcher(goal), []
    assessed = {digest(reference(row)): row for row in rows}
    for item in base:
        row = item["row"]
        for step in row["steps"] or () if row["kind"] == "procedure" else ():
            names = [step.get("id"), step.get("action"), *(output["name"] for output in step.get("outputs") or ())]
            names = [name for name in names if isinstance(name, str)]
            match = find(dict(kind="step", id=step.get("id"), operation=step.get("id"), revision=row["revision"]), names)
            if match:
                found.append((match, step, assessed[item["key"]]))
    if not found:
        return []
    jobs = operations.step_jobs(store, state)
    stored, result = operations.stored_steps(jobs), []
    for match, step, row in sorted(found, key=lambda item: item[0]["rank"]):
        snapshot = state["stages"][row["revision"]]
        try:
            bound = step in registry.bound_steps(snapshot["contract"])
        except (ValueError, KeyError, TypeError, AttributeError):
            bound = False
        permitted = row["authority"]["state"] == "PERMITTED"
        result.append(dict(
            procedure=reference(row), step=step.get("id"), action=step.get("action"),
            match={name: match[name] for name in ("reason", "terms")}, bound=bound, problem=obstacle(row, judged=True),
            results=step_results(store, snapshot, step, jobs, stored) if bound and permitted else []))
    return result


def partial_page(found, command, limit, after):
    """Return one page of the steps and their results. A step without a result takes one place, as a result does."""
    places = [(number, place) for number, row in enumerate(found) for place in range(len(row["results"]) or 1)]
    revision = digest([[row["procedure"], row["step"], [[item["request_id"], item["result_digest"]] for item in row["results"]]]
                       for row in found])
    start, end, following = page(len(places), revision, command, limit, after, option="--partial-after",
                                 listed="the list of steps and stored results")
    shown = {}
    for number, place in places[start:end]:
        row = shown.setdefault(number, dict(found[number], results=[], results_total=len(found[number]["results"])))
        row["results"] += found[number]["results"][place:place + 1]
    return dict(partial=list(shown.values()),
                partial_total=dict(steps=len(found), results=sum(len(row["results"]) for row in found)), partial_next=following)


def step_results(store, snapshot, step, jobs, stored):
    """Return the stored results that the launcher can use for one step of this revision, the newest first."""
    result = {}
    for job in jobs:
        rows = {row["id"]: row for row in job["steps"]}
        values, used = registry.step_values(snapshot["contract"], step, job["request"]["input"]), registry.used_results(step, rows)
        if values is None or used is None:
            continue
        key = registry.step_key(store.key, snapshot, step, values, used)
        if key not in result and any(row.get("key") == key for row in job["steps"]) and (row := stored(key)):
            result[key] = dict(request_id=row["request_id"], inputs=values, result=row["result"],
                               result_digest=row["result_digest"])
    return list(result.values())


def search_result(rows, revision):
    """Return the part of a search that the journal keeps: each matched candidate and the key of each other one."""
    states = [row["applicability"]["state"] for row in rows]
    found = [dict(reference=reference(row), state=row["applicability"]["state"], available=row["availability"]["available"],
                  authority=row["authority"]["state"], match=row["match"]) for row in rows if row["match"]]
    return dict(catalogue_revision=revision, total=len(rows), matched=len(found),
                states={name: states.count(name) for name in STATES}, candidates=found,
                unmatched=[digest(reference(row)) for row in rows if not row["match"]])


def stored_searches(store, state):
    return {key: row for key, row in state.get("procedure_searches", {}).items() if row["session"] == store.session}


def stored_search(store, state, search):
    found = stored_searches(store, state)
    require(search in found, f"unknown search {search}. List the searches with: "
                             + shlex.join(command_line(store.session, "searches")))
    return found[search]


def require_protocol(store, state, revision, snapshot, request):
    """Require the selected method and its protocol evidence before a local run."""
    contract = snapshot["contract"]
    definition = registry.definition(contract)
    needed = protocol_conditions(definition)
    conditions = contract.get("conditions")
    require(type(conditions) is dict, "procedure conditions are not declared")
    open_scope = [name for name, value in conditions.items() if value is None]
    require(not open_scope, "open procedure conditions: " + ", ".join(open_scope))
    search = request.get("procedure_search")
    if "procedure_search" not in request:
        require(not needed, "open protocol conditions: " + ". ".join(needed) +
                ". Supply a selected procedure search with evidence in procedure_search.")
        return
    require(isinstance(search, str) and re.fullmatch(r"[0-9a-f]{16}", search),
            "procedure_search: expected a stored search ID")
    record = stored_search(store, state, search)
    selection = record.get("selection") or {}
    require(selection.get("kind") == "procedure" and selection.get("id") == contract["operation"]
            and selection.get("revision") == revision, "procedure_search: selection differs from the active method revision")
    require(encode(record["conditions"]) == encode(request.get("conditions", {}))
            and encode(record["input"]) == encode(request["input"]),
            "procedure_search: conditions or input differ from the selected search")
    row = dict(statement(snapshot)["fields"], kind="procedure", id=contract["operation"],
               require_input=contract.get("require_input"))
    stated, _ = stated_conditions(row, record)
    answers = [answer for answer in record["answers"] if answer["condition"] in stated]
    assessed = applicability(stated, read_answers(answers, stated.keys()), strict=True)
    require(assessed["state"] == "applies",
            "protocol evidence does not establish: " + ". ".join(
                item["condition"] for item in (*assessed["differs"], *assessed["unknown"])))


def selection_view(store, state, record, rows):
    """Return the recorded selection with its present problem, the other usable candidates and the runs since then."""
    selected = record["selection"]
    if selected is None:
        return None
    own = reference(selected)
    row = next((row for row in rows if reference(row) == own), None)
    problem = obstacle(row, judged=True) if row else "the catalogue no longer holds this revision"
    runs = [dict(request_id=ident, revision=job["revision"], status=job["status"]) for ident, job in state["jobs"].items()
            if job.get("operation") == selected["operation"] and job.get("revision") == selected["revision"]
            and job.get("prepared_at", 0) >= selected["recorded_at"] and operations.own_job(store, job)]
    return dict({name: value for name, value in selected.items() if name != "operation"},
                usable=problem is None, problem=problem,
                alternatives=[reference(row) for row in rows if obstacle(row) is None and reference(row) != own], runs=runs)


class MethodVisibilityChanged(ValueError):
    """The governed resource cannot be recorded in the current search."""


def record_search(store, search, request, result, scope, rows, *, current=None):
    """Store the result of a search in the private journal and return its selection."""
    with store.transaction() as state:
        if current is not None and not current():
            raise MethodVisibilityChanged("method visibility changed before recording the search")
        record = state.setdefault("procedure_searches", {}).setdefault(
            search, dict(session=store.session, **request, selection=None, history=[]))
        earlier = {name: record.get(name) for name in result}
        if earlier != result:
            if "recorded_at" in record:
                del earlier["unmatched"]
                record["history"].append(dict(earlier, recorded_at=record["recorded_at"]))
            record.update(result, scope=scope, recorded_at=time.time())
        return selection_view(store, state, record, rows)


def governed_method_base(store, base, revision, request):
    """Add the owner's current resource method to the exact question's candidate catalogue."""
    from .method_publication import consumer_candidate

    governed = consumer_candidate(store, request["goal"], request["conditions"], revision)
    if governed is None:
        return base, revision, None
    return [*base, governed], digest([revision, reference(governed["row"])]), governed


def find(store, goal=None, *, conditions=None, data=None, answers=None, search=None, limit=PAGE, after=None, partial_after=None,
         record=True, _include_published_method=True):
    """Search the stored procedures and the capabilities for a goal, and record the result in the private journal.

    `record=False` changes no journal. The reply then holds no search ID for a goal without a stored search.
    """
    require(goal is not None or search is not None, "give a goal or --search")
    original_search = search
    state = store.snapshot()
    if search is None:
        request = search_request(goal, conditions, data, answers)
    else:
        require(goal is None, "give a goal or --search")
        request = {name: stored_search(store, state, search)[name] for name in SEARCH_FIELDS}
    base, original_revision = candidate_base(store, state)
    if _include_published_method:
        base, revision, governed = governed_method_base(store, base, original_revision, request)
    else:
        revision, governed = original_revision, None

    def without_method():
        arguments = (dict(search=original_search) if original_search else
                     dict(goal=request["goal"], conditions=request["conditions"], data=request["input"],
                          answers=request["answers"]))
        return find(store, **arguments, limit=limit, after=after, partial_after=partial_after, record=False,
                    _include_published_method=False)

    rows = candidates(store, state, request, strict=search is None, base=base,
                      keep_applicable_answers=not _include_published_method)
    if search is None:
        # Two orders of the same answers are one search.
        request["answers"] = [dict(condition=name, **row) for name, row in sorted(read_answers(
            request["answers"], {row["condition"] for row in request["answers"]}).items())]
        search = digest([store.session, *(request[name] for name in SEARCH_FIELDS)])[:16]
    command, stored = command_line(store.session, "find", "--search", search), stored_searches(store, state).get(search)
    if not record:
        from .interface import find as contract_row, form

        # The caller has a tool and no terminal.
        search, command = search if stored else None, form(contract_row("procedure.find"), "action_service")["tool"]
    start, end, following = page(len(rows), revision, command, limit, after)
    partial = partial_page(partial_matches(store, state, request["goal"], base, rows), command, limit, partial_after)
    result, policy = search_result(rows, revision), resolve(store, state)
    scope = dict(project=store.key, session=store.session, locations=policy["locations"], policy_revision=policy["revision"])
    if record:
        try:
            selection = record_search(store, search, request, result, scope, rows,
                                      current=governed["current"] if governed else None)
        except MethodVisibilityChanged:
            return without_method()
    else:
        selection = selection_view(store, state, stored, rows) if stored else None
    questions = {}
    for row in rows:
        for item in row["applicability"]["unknown"] if row["match"] else ():
            questions.setdefault(item["condition"], dict(item, candidates=0))["candidates"] += 1
    response = dict(
        status="FOUND" if result["matched"] else "NO_MATCH", search=search, goal=request["goal"], scope=scope,
        catalogue_revision=revision, complete=start == 0 and end == len(rows), total=len(rows), matched=result["matched"],
        states=result["states"], candidates=rows[start:end],
        questions=sorted(questions.values(), key=lambda row: -row["candidates"]),
        usable=[reference(row) for row in rows if obstacle(row) is None],
        **partial, selection=selection, next=following)
    response["coverage"] = dict(assessed=len(rows), returned=end-start, start=start, end=end,
                                inventory_revision=original_revision)
    if governed is not None:
        if not governed["current"]():
            # Reopen the ordinary sibling candidates without delivering the withdrawn resource.
            return without_method()
        selected = next((row for row in rows if reference(row) == reference(governed["row"])
                         and obstacle(row) is None), None)
        if selected is not None:
            response["selected_method"] = dict(reference=reference(selected), evidence=governed["evidence"],
                                               use="selected as method evidence for the original question")
    elif end == len(rows):
        # This reader assesses the entire revision even when it projects one page.
        # A lexical match cannot stand in for the owner's exact method binding.
        from .acquisition import method_gap
        gap = method_gap(store, request["goal"], request["conditions"], original_revision, allow_acquisition=record)
        if gap is not None:
            response["knowledge"] = gap
            response["method_status"] = "NO_MATCH"
    return response


def search_changes(store, state, searches):
    """Compare stored searches with the present catalogue. Yield (search, record, changes, present candidates)."""
    base, revision = candidate_base(store, state) if searches else ([], None)
    for search, record in sorted(searches.items(), key=lambda pair: (pair[1]["recorded_at"], pair[0])):
        # The digest fixes the text of a candidate, so an earlier match stays valid.
        known = dict.fromkeys(record["unmatched"]) | {digest(row["reference"]): row["match"] for row in record["candidates"]}
        request = {name: record[name] for name in SEARCH_FIELDS}
        scoped_base, _, _ = governed_method_base(store, base, revision, request)
        rows = candidates(store, state, request, base=scoped_base, known=known)
        before, after = ({digest(row["reference"]): row for row in found}
                         for found in (record["candidates"], search_result(rows, None)["candidates"]))
        facts = lambda row: {name: row[name] for name in ("state", "available", "authority")}
        changes = dict(
            added=[row["reference"] for key, row in after.items() if key not in before],
            removed=[row["reference"] for key, row in before.items() if key not in after],
            changed=[dict(reference=row["reference"], before=facts(row), after=facts(after[key]))
                     for key, row in before.items() if key in after and facts(row) != facts(after[key])])
        yield search, record, changes, rows


def repeat_command(store, search):
    return shlex.join(command_line(store.session, "find", "--search", search))


def searches(store, search=None):
    """List the stored searches of the session and compare each one with the present catalogue."""
    state = store.snapshot()
    require(resolve(store, state)["harness"], "harness off")
    chosen = stored_searches(store, state) if search is None else {search: stored_search(store, state, search)}
    result = []
    for key, record, changes, rows in search_changes(store, state, chosen):
        selected = record["selection"]
        if selected and all(reference(row) != reference(selected) for row in rows):
            # The owner can choose a candidate without an agreeing word.
            rows = candidates(store, state, {name: record[name] for name in SEARCH_FIELDS})
        result.append(dict(
            search=key, goal=record["goal"], conditions=record["conditions"], recorded_at=record["recorded_at"],
            catalogue_revision=record["catalogue_revision"], scope=record["scope"],
            status="CHANGED" if any(changes.values()) else "CURRENT", matched=record["matched"], **changes,
            selection=selection_view(store, state, record, rows), history=record["history"],
            repeat=repeat_command(store, key)))
    return dict(status="COMPLETE", total=len(result), searches=result)


def affected(store, state):
    """Return the stored searches of the session whose result differs from the present catalogue."""
    return [dict(search=key, goal=record["goal"], **changes, repeat=repeat_command(store, key))
            for key, record, changes, _ in search_changes(store, state, stored_searches(store, state))
            if any(changes.values())]


def choose(store, search, ident, *, revision=None, kind=None, reason=None):
    """Record the selection of the owner for one search. It activates nothing and permits no run."""
    reason = text(reason)
    with store.transaction() as state:
        record = stored_search(store, state, search)
        base, current = candidate_base(store, state)
        rows = candidates(store, state, {name: record[name] for name in SEARCH_FIELDS}, base=base)
        named = [row for row in rows if row["id"] == ident and kind in (None, row["kind"])]
        require(named, f"unknown {kind or 'procedure or capability'} {ident}")
        require(len({row["kind"] for row in named}) == 1,
                f"{ident} names a capability and a procedure. Add --kind capability or --kind procedure")
        known = ", ".join(str(row["revision"]) for row in named)
        if revision is None:
            named = [row for row in named if row["availability"]["active"]]
            require(named, f"{ident} has no active revision. Stored revisions: {known}")
        else:
            named = [row for row in named if str(row["revision"]) == revision]
            require(named, f"unknown revision {revision} of {ident}. Stored revisions: {known}")
        row = named[0]
        problem = obstacle(row, judged=True)
        require(problem is None, f"{ident} is not usable for this search. {problem}")
        earlier = record["selection"]
        if earlier is None or reference(earlier) != reference(row) or earlier["reason"] != reason:
            if earlier is not None:
                record["history"].append(dict(selection=earlier, recorded_at=earlier["recorded_at"]))
            record["selection"] = dict(reference(row), operation=row["operation"], reason=reason,
                                       catalogue_revision=current, recorded_at=time.time())
        return dict(status="SELECTED", search=search, **selection_view(store, state, record, rows))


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

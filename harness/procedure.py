"""Discover helpers without importing them. Compile approved typed records in the registry."""

import ast
import re
from pathlib import Path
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
    words = set(re.findall("[a-z0-9]+", operation.lower()))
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
            if words <= set(re.findall("[a-z0-9]+", label.lower()))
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


def procedure_section(ancestors):
    for _, title in reversed(ancestors):
        if REFERENCE_SECTION.search(title):
            return False
        if PROCEDURE_SECTION.search(title):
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
    pending = [(root / text(name), None, "", 0) for name in indexes]
    documents, gaps, seen = [], [], set()
    while pending and len(seen) < 100:
        path, origin, fragment, depth = pending.pop(0)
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
            require(path.stat().st_size <= 2_000_000, "Markdown document exceeds 2 MB")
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
                and procedure_section(ancestors)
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
                if depth < 4 and (depth == 0 or subject or decision):
                    pending.append(
                        (
                            path.parent / unquote(link.path) if link.path else path,
                            name,
                            unquote(link.fragment),
                            depth + 1,
                        )
                    )
                elif depth == 4 and (subject or decision):
                    gaps.append(
                        dict(
                            path=name,
                            locator=locator,
                            reason="project index depth limit reached",
                        )
                    )
        documents.append(
            dict(
                path=name,
                index=origin,
                fragment=fragment,
                sha256=digest(raw),
                passages=passages,
            )
        )
    if pending:
        gaps.append(dict(reason="project index document limit reached"))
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
    import json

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
            import json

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
            dependencies=["record.json", "resource_model.py"],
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
            "resource_model.py": (
                operations.ROOT / "kb/resource_model.py"
            ).read_bytes(),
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

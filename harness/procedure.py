"""Discover helpers without importing them. Compile approved typed records in the registry."""

import ast
import re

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


def inspect(store, request_id):
    job = operations.job_action(store, "status", request_id)
    with store.transaction() as state:
        require(resolve(store, state)["harness"], "harness off")
        matches = [
            r["request_id"]
            for r in state["jobs"].values()
            if signature(r) == signature(job)
        ]
        active = state["active"].get(job["operation"])
        if active:
            registry.snapshot_for(state, job["operation"], active)
    helpers, errors = local_helpers(store.project, job["operation"])
    return dict(
        operation=job["operation"],
        status=job["status"],
        revision=active,
        matching_requests=matches,
        candidates=helpers,
        errors=errors,
        search=job.get("evidence", {}).get("lookup"),
        gap=job.get("gap"),
        gaps=job.get("knowledge_gaps", []),
        next="execute" if active else "review helper" if helpers else "review source",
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
    operations.route(text(spec["role"]), "local-retrieval")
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

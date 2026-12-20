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
        relevance=job.get("evidence", {}).get("relevance"),
        coverage=job.get("evidence", {}).get("coverage", []),
        project_gaps=job.get("evidence", {}).get("project_gaps", []),
        catalog_gaps=job.get("evidence", {}).get("catalog_gaps", []),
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

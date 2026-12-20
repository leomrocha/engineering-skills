"""Render independently checkable report sections from supplied evidence.

No section grants authority or runs a model. Keep draft flags and technical results separate.
"""

from collections import Counter
from decimal import Decimal
import re
import runpy

from . import operations
from .state import digest, require, text


def labels(obj, names):
    return [text(obj[name]) for name in names.split()]


def entries(items):
    require(type(items) is list and items, "supply a nonempty list")
    return items


def names(items):
    require(type(items) is list, "expected a list of identifiers")
    return [text(item) for item in items]


def unique(items):
    result = names(items)
    require(len(set(result)) == len(result), "duplicate identifier")
    return result


def cell(value):
    return text(str(value)).replace("\\", "\\\\").replace("|", "\\|")


def table(headings, rows):
    return "\n".join(
        "| " + " | ".join(map(cell, row)) + " |"
        for row in [headings, ["---"] * len(headings), *rows]
    )


def count(n):
    require(type(n) is int and n >= 0, "expected a nonnegative integer count")
    return f"{n:,}"


def dictionary(data):
    definitions = data["terms"]
    require(type(definitions) is dict and definitions, "define each term")
    return "\n".join(f"- {text(k)} — {text(v)}" for k, v in definitions.items())


def pipeline(data):
    """Count distinct supported items per stage against the corresponding population."""
    rows = []
    for step in entries(data["steps"]):
        operation, location, unit = labels(step, "operation location unit")
        done = set(names(step["done"]))
        ratio = percent = "–"
        value = f"{count(len(done))} {unit}"
        if step["population"] is None:
            value += ", total target –"
        else:
            population = set(names(step["population"]))
            require(
                done <= population,
                f"{operation} includes items outside the denominator",
            )
            total = len(population)
            value += f" of {count(total)} {text(step['denominator'])}"
            ratio = f"{count(len(done))} / {count(total)}"
            if total:
                percent = f"{len(done) / total:.1%}"
        rows.append([operation, location, value, ratio, percent])
    return table(
        [
            "Operation",
            "Output location",
            "Count and denominator",
            "Ratio",
            "Percentage",
        ],
        rows,
    )


# Keys describe what this report measures. Each output location comes from the current input.
STORAGE = {
    "discovery_source": "One row describes a source and edition",
    "discovery_record": "One row locates an item and stores plain text in discovery_record.content",
    "discovery_fts": "SQLite indexes discovery text for keyword search",
    "kb_fact": "One row identifies an imported fact",
}


def inventory(data):
    db, directory = labels(data, "database directory")
    files = data["files"]
    require(type(files) is dict, "map each relative file path to its type")
    types = Counter(text(kind) for kind in files.values())
    originals = set(text(k) for k in files)
    linked = names(data["local_targets"])
    missing = set(linked) - originals
    sources = Counter(names(data["register"]))
    repeat = ", ".join(
        f"{count(n)} IDs × {copies}"
        for copies, n in sorted(Counter(sources.values()).items())
    )
    measures = [
        ["Files", count(len(files)), "files"],
        ["Source volume", count(data["file_bytes"]), "bytes"],
    ]
    measures.extend([key, count(n), "files"] for key, n in sorted(types.items()))
    if "with_entries" in data:
        indexed = set(names(data["with_entries"]))
        pages = set(names(data["with_text"]))
        require(pages <= indexed <= originals, "file coverage mismatch")
        measures.extend(
            [
                ["Files with entries", count(len(indexed)), "files"],
                ["Files with text", count(len(pages)), "files"],
            ]
        )
    if data.get("derivative"):
        measures.append(["Extraction output", text(data["derivative"]), "path"])
    tables = []
    for k, n in data["rows"].items():
        require(k in STORAGE, f"unknown table {k}")
        tables.append([k, STORAGE[k], count(n)])
    parts = [
        f"## {directory}",
        table(["Inventory", "Value", "Unit"], measures),
        f"Git policy — {text(data['tracking'])}",
        f"{text(data['register_path'])} — {count(sum(sources.values()))} lines, {count(len(sources))} distinct source IDs. {repeat}",
        f"## {db}",
        table(["SQLite table", "Contents", "Rows"], tables),
        table(
            ["Storage", "Bytes"],
            [
                ["SQLite database", count(data["database_bytes"])],
                ["Inline data", count(data["inline_bytes"])],
                ["Plain text", count(data["text_bytes"])],
            ],
        ),
        table(
            ["Media reference", "Count"],
            [
                ["Local links", count(len(linked))],
                ["Distinct files in " + directory, count(len(set(linked) & originals))],
                ["External URLs", count(len(names(data["urls"])))],
            ],
        ),
    ]
    if missing:
        parts.append("Unresolved paths — " + ", ".join(sorted(missing)))
    return "\n\n".join(parts)


def cache(data):
    project, source, path, actor, trigger, created, refresh, lifetime = labels(
        data, "project source path actor trigger created refresh lifetime"
    )
    require(source != path, "cache path equals source")
    return "\n\n".join(
        [
            f"## {project} search cache",
            f"{actor} runs `kb/search_index.py build` on {source} to write {path}.",
            f"Trigger — {trigger}. Lifetime — {lifetime}. Searches read the cache without refreshing it.",
            f"Filesystem creation — {created}. Refresh evidence — {refresh}.",
            table(
                ["Operation", "Input", "Result"],
                [
                    labels(item, "operation input result")
                    for item in entries(data["observations"])
                ],
            ),
        ]
    )


def bibliography(data):
    author, year, title, edition, language, path, pages, task = labels(
        data, "author year title edition language path pages task"
    )
    passage = data["passage_language"]
    result = f"{author} ({year}). {title}. {edition}. {language}. {path}, {pages}.\n\nPassage language — {text(passage) if passage else 'UNKNOWN'}. Pending operation — {task}."
    if "translation" in data:
        result += f"\n\n{text(data['original'])} — {text(data['translation'])} ({text(data['translation_source'])})"
    return result


def answer(data):
    question, source = labels(data, "question locator")
    replies = entries(data["answers"])
    require(len(replies) == 1, "supply one answer for this question")
    return f"{question} — {text(replies[0])} ({source})"


def comparison(data):
    """Compare two measurements at one identical stage with compatible semantics."""
    keys = "input operation format stage property unit conditions"
    left, right = data["left"], data["right"]
    basis = labels(left, keys)
    require(basis == labels(right, keys), "comparison scope differs")
    output = []
    for side in (left, right):
        tool, owner, locator = labels(side, "tool owner locator")
        value = side["value"]
        require(
            type(value) in (str, int, float, bool)
            and (type(value) is not str or value.strip()),
            "missing observation",
        )
        require(
            "samples" not in side
            or (type(side["samples"]) is int and side["samples"] > 0),
            "no samples",
        )
        output.append([tool, owner, locator, value])
    require(output[0][:2] != output[1][:2], "indistinguishable comparison routes")
    return "\n\n".join(
        [
            "## " + basis[1],
            " · ".join(basis),
            table(
                ["Route", "Owner", "Source", basis[4] + " (" + basis[5] + ")"], output
            ),
            text(data["consequence"]),
        ]
    )


def capabilities(data):
    rows = []
    for item in entries(data["items"]):
        row = labels(item, "name owner input operation output reuse locator")
        require(row[5] in ("direct", "algorithm", "procedure"), "identify reuse type")
        rows.append(row)
    require(
        len(rows) == len(set(r[0] for r in rows))
        and set(unique(data["required"])) == {r[0] for r in rows},
        "inventory does not match required capabilities",
    )
    return table(
        ["Capability", "Owner", "Input", "Operation", "Output", "Reuse", "Source"], rows
    )


def action(data):
    """Review an operator trace. The result cannot authorize any action."""
    intent = text(data["intent"])
    effects = names(data["effects"])
    steps = names(data["events"])
    if effects:
        require(
            intent == "execution" and data.get("authorized") is True,
            "action lacks execution authority",
        )
        require(
            set(effects) <= set(names(data["permitted"])),
            "action outside authorized scope",
        )
        if data.get("plan_first"):
            require(
                steps.index("plan") < steps.index("approval") < steps.index("effect"),
                "plan and approval must precede effects",
            )
    if "duplicate_database" in effects:
        raise ValueError("use a read-only source for reporting")
    if data.get("private"):
        require(
            data.get("ignored") is True and data.get("tracked") is False,
            "private destination mismatch",
        )
    if "revision" in data:
        require(
            data["revision"] == text(data["original"])
            and set(names(data["preserve"])) <= set(names(data["retained"])),
            "revision lost content or changed destination",
        )
    if "draft" in steps:
        require(
            steps.index("route") < steps.index("skills") < steps.index("draft"),
            "late skill selection",
        )
    require(not data.get("decision") or intent == "decision", "unsupported decision")
    if data.get("delegated"):
        require(
            data.get("assignments")
            and data.get("writers") == [text(data["coordinator"])],
            "missing assignment or competing writers",
        )
    if "prior_results" in data:
        require(
            not (set(effects) & set(names(data["prior_results"])))
            or text(data.get("changed_input")),
            "repeat requires changed inputs",
        )
    if data.get("role") == "acquisition":
        require(not set(effects) - {"acquire", "verify_transfer"}, "acquisition scope")
    return f"{intent} — {', '.join(effects) or 'no actions'}"


def claim(data):
    subject, kind, answer, locator = labels(data, "subject kind answer locator")
    require(
        kind == text(data["evidence_class"]), "evidence class differs from conclusion"
    )
    require(kind not in names(data.get("deferred", [])), "deferred conclusion")
    if kind == "drawing" and data.get("resolution") == "uncertain":
        answer = "Uncertain — " + answer
    if kind == "passage":
        require(answer in text(data["passage"]), "quotation absent from passage")
    if kind == "drawing":
        for feature in entries(data["observations"]):
            labels(feature, "sheet region stroke")
            require(
                feature["original"] is True and feature["visible"] is True,
                "unresolved drawing evidence",
            )
        require(
            set(unique(data["sheets"])) == {o["sheet"] for o in data["observations"]},
            "target sheet coverage",
        )
        if data.get("contradiction"):
            require(
                data.get("resolution") in ("revised", "uncertain"),
                "unresolved contradiction",
            )
        if data.get("alternatives"):
            require(
                len({text(x["scale"]) for x in entries(data["alternatives"])}) == 1,
                "different comparison scales",
            )
            alternatives = unique([v["name"] for v in data["alternatives"]])
            answer += " · Alternatives — " + ", ".join(alternatives)
            if data.get("alternative"):
                require(
                    data["alternative"] in alternatives,
                    "selection outside alternatives",
                )
        if data.get("alternative"):
            answer += (
                " · Selection — "
                + text(data["alternative"])
                + " ("
                + text(data["decision_source"])
                + ")"
            )
        if "analogy" in data:
            name, date, source = labels(data["analogy"], "feature date source")
            require(name == subject, "analogy describes a different feature")
    if "lookup" in data:
        scope, status = labels(data["lookup"], "scope status")
        if status != "complete":
            labels(data["lookup"], "fallback original")
    if "helper" in data:
        receipt = data["helper"]
        require(
            receipt["status"] == "VERIFIED"
            and receipt["output_digest"] == digest(receipt["result"]),
            "helper result missing or changed",
        )

    if "checker" in data:
        summary = data["checker"]
        require(
            summary["exit_code"] == 0 and summary["complete"] is True,
            "incomplete checker output",
        )
        require(
            summary["unavailable"] == [] and summary["pending"] == [],
            "open checker findings",
        )
    prefix = "Proposition — " if kind == "proposal" else ""
    return f"{prefix}{subject} — {answer} ({locator})"


def completion(data):
    """Only explicit pass receipts fulfill dependencies. Keep open items visible."""
    tasks = entries(data["tasks"])
    keys = unique([t["name"] for t in tasks])
    checks = data["checks"]
    rows = []
    missing = {}
    for task in tasks:
        depends = unique(entries(task["requires"]))
        gaps = [k for k in depends if checks.get(k) != "PASS"]
        if gaps:
            missing[task["name"]] = gaps
        rows.append([task["name"], "OPEN" if gaps else "DONE", ", ".join(gaps) or "–"])
    endpoint = set(unique(entries(data["endpoint"])))
    absent = endpoint - set(keys)
    return dict(
        markdown=table(["Operation", "Result", "Missing checks"], rows),
        open_checks=missing,
        missing_outputs=sorted(absent),
        complete=not (endpoint.intersection(missing) or absent),
    )


def planning(data):
    from .planning import plan

    result = plan(data)
    alternatives = {row["id"]: row for row in result["alternatives"]}
    blocks = [result["request"]["decision"]]
    for group in result["comparison_groups"]:
        blocks.append(f"**{group['outcome']}** · {group['scope']}")
        rows = []
        for ident in group["alternatives"]:
            row = alternatives[ident]
            stages = "; ".join(
                f"{s['method']} ({s['protocol']})" for s in row["stages"]
            )
            cost = row["cost"]
            rows.append(
                [
                    ident,
                    row["first_useful_output"],
                    stages,
                    ", ".join(row["source_refs"]) or "Project procedure contract",
                    "Unknown"
                    if cost is None
                    else f"{cost['amount']} {cost['unit']} ({cost['basis']})",
                    row["uncertainty"] or "Unknown",
                    row["rework_risk"] or "Unknown",
                    row["stop_condition"],
                ]
            )
        blocks.append(
            table(
                [
                    "Route",
                    "First output",
                    "Methods and protocols",
                    "Evidence",
                    "Cost",
                    "Uncertainty",
                    "Rework risk",
                    "Stop condition",
                ],
                rows,
            )
        )
    for unavailable in result["unavailable"]:
        blocks.append(
            f"**{unavailable['id']}** requires {unavailable['prerequisite']}."
        )
    recommendation = result["recommendation"]
    if recommendation["route_id"]:
        blocks.append(
            f"**Recommendation** · {recommendation['route_id']}. "
            f"{recommendation['reason']} Recheck if {recommendation['change_condition']}"
        )
    else:
        blocks.append(recommendation["reason"])
    if result["revision_conflict"]:
        blocks.append(f"**Route revision conflict** · {result['revision_conflict']}.")
    if result["proposed_method"]:
        blocks.append(result["proposed_method"]["method"])
    return dict(markdown="\n\n".join(blocks), plan=result, complete=bool(alternatives))


def quote_has_finding(raw, quote, value, unit):
    """Match complete quantity tokens within the quote's spans in the artifact."""
    suffix = rf"\s*{re.escape(unit)}(?!\s*[/·⋅^])" if unit else ""
    if type(value) in (int, float):
        number = r"([+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?)"
        pattern = rf"(?<![\w.,+−-]){number}{suffix}(?![\w]|[.,]\d)"
        matches = [
            (match, Decimal(match[1].replace("−", "-")) == Decimal(str(value)))
            for match in re.finditer(pattern, raw)
        ]
    elif type(value) is str and value.strip():
        pattern = rf"(?<!\w){re.escape(value)}{suffix}(?!\w)"
        matches = [(match, True) for match in re.finditer(pattern, raw, re.I)]
    else:
        return False

    for excerpt in re.finditer(re.escape(quote), raw):
        found = [
            correct
            for match, correct in matches
            if excerpt.start() <= match.start() and match.end() <= excerpt.end()
        ]
        if not found or not all(found):
            return False
    return True


def stage_findings(data):
    """Match the supplied draft and report independently against stage evidence."""

    def keyed(rows):
        values = {text(row["id"]): row for row in rows}
        require(len(values) == len(rows), "duplicate finding or evidence ID")
        return values

    sources = keyed(data["source_records"])
    expected = {}
    for criterion in data["stage"]["required_findings"]:
        ident = text(criterion["id"])
        require(ident not in expected, "duplicate required finding")
        source = sources[text(criterion["source_id"])]
        observed = keyed(source["findings"])[ident]
        expected[ident] = dict(
            id=source["id"],
            kind=text(source["kind"]),
            revision=source["revision"],
            locator=text(source["locator"]),
            value=observed["value"],
            unit=observed.get("unit"),
        )
    require(expected, "supply the stage's required findings")
    checks, errors = {}, []
    for kind in ("draft", "report"):
        artifact = data[kind]
        raw = artifact["text"]
        require(type(raw) is str, "expected supplied artifact text")
        claims = keyed(artifact["findings"])
        label = text(artifact["id"])
        for ident, source in expected.items():
            claim = claims.get(ident, {})
            quote = claim.get("quote")
            kinds = []
            if not isinstance(quote, str) or not quote.strip() or quote not in raw:
                kinds.append("omission")
            elif not quote_has_finding(raw, quote, source["value"], source["unit"]):
                kinds.append("unresolved_text")
            if claim and any(
                claim.get(key) != source[key] for key in ("kind", "revision", "locator")
            ):
                kinds.append("attribution")
            if (
                claim
                and claim.get("source_id") != source["id"]
                and "attribution" not in kinds
            ):
                kinds.append("attribution")
            if claim and (
                claim.get("value") != source["value"]
                or claim.get("unit") != source["unit"]
            ):
                kinds.append("contradiction")
            for error in kinds:
                errors.append(
                    dict(
                        deliverable=kind,
                        artifact=label,
                        finding=ident,
                        error=error,
                        original_source=source,
                    )
                )
        checks[kind] = dict(
            artifact=label,
            sha256=digest(raw.encode("utf-8")),
            scope="Supplied artifact text and structured findings",
        )
    markdown = (
        "\n".join(
            f"- {row['deliverable']} · {row['finding']} · {row['error']} · {row['original_source']['locator']}"
            for row in errors
        )
        or "The supplied draft and report contain the required findings and source references."
    )
    return dict(
        markdown=markdown, complete=not errors, deliverables=checks, errors=errors
    )


RENDERERS = {
    fn.__name__: fn
    for fn in (
        dictionary,
        pipeline,
        inventory,
        cache,
        bibliography,
        answer,
        comparison,
        capabilities,
        action,
        claim,
        completion,
        planning,
        stage_findings,
    )
}


def report(request):
    """Run the same route as the operator launcher, then a bounded writing check."""
    route = operations.route(
        request.get("role", "independent-technical-reviewer"), "local-retrieval"
    )
    sections = entries(request["sections"])
    kinds = [s.get("kind") if isinstance(s, dict) else None for s in sections]
    output = []
    errors = []
    for i, section in enumerate(sections):
        kind = kinds[i]
        try:
            if kind == "comparison" and "capabilities" in kinds:
                require("capabilities" in kinds[:i], "inventory precedes comparison")
            if (
                kind == "claim"
                and section["data"].get("kind") == "proposal"
                and "comparison" in kinds
            ):
                require("comparison" in kinds[:i], "compare before recommending")
            result = RENDERERS[kind](section["data"])
            output.append(dict(markdown=result) if type(result) is str else result)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            errors.append(dict(section=i, kind=kind, reason=str(error)))
            output.append(dict(markdown="", gap=str(error)))
    markdown = "\n\n".join(x["markdown"] for x in output if x["markdown"])
    draft = None
    if markdown:
        check = runpy.run_path(
            str(operations.ROOT / "skills/engineering-controlled-language/check.py")
        )["review"]
        draft = check(
            dict(
                text=markdown,
                request_id=text(request["request_id"]),
                owner="engineering-writing",
                original_request=text(request["original_request"]),
            )
        )
    return dict(
        status="BLOCKED"
        if errors
        else "REVIEW"
        if any(o.get("complete") is False for o in output)
        else "RENDERED",
        route=route["skill_digests"],
        sections=output,
        markdown=markdown,
        gaps=errors,
        draft=draft,
        scope="Checks supplied records only. Review sources, engineering interpretation and prose separately.",
    )

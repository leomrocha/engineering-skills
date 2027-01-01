"""Render independently checkable report sections from supplied evidence.

No section grants authority or runs a model. Keep draft flags and technical results separate.
"""

from collections import Counter
from decimal import Decimal
import functools
import json
import math
import re
import runpy
from functools import lru_cache

from . import flags, operations  # operations puts kb/ on the import path
from .checks import check_warning
from .decision_memory import summary as decision_summary, warning_text
import lineage
import units
from .state import ACCESS_VALUE, condition_text, digest, printable, require
from .state import text as supplied_text

# An absolute path, a file address, a drive path or a network path.
PRIVATE_PATH = re.compile(r"(?:^|[^A-Za-z0-9])/(?:home|Users|private|tmp|mnt|var|etc|root)/|\bfile:\S|(?<![A-Za-z])[A-Za-z]:[\\/]|\\\\", re.I)
PRIVATE_VALUE = re.compile(PRIVATE_PATH.pattern + r"|[?&](?:q|query|token|key)=|" + ACCESS_VALUE.pattern, re.I)


def identifier(value):
    """Return an ID. It holds no special space, so two IDs that look equal are equal."""
    return supplied_text(value, strict=True)


def text(value):
    """Return a supplied text unchanged. A no-break space is a space of the text. A line break is refused."""
    require(printable(value) and value.strip(), "expected text")
    return value


def reason_of(error):
    """The text of an error. An absent key of a record gives the name of the field."""
    return f"the record lacks the field {error.args[0]}" if isinstance(error, KeyError) and error.args else str(error)


# Fields that decide the meaning of a value, with the words that the text shows before each one.
QUALIFIERS = {"uncertainty": "uncertainty", "tolerance": "tolerance", "samples": "samples", "datum": "datum",
              "edition": "edition", "issued": "issued", "grade": "grade", "grade_basis": "grade basis",
              "scope": "scope", "conditions": "conditions"}


def quantity_text(row, *, key="value", skip=()):
    """The value of a record with its unit and each supplied field that decides its meaning."""
    unit = row.get("unit")
    shown = f"{row.get(key)} {unit}" if unit and "unit" not in skip else str(row.get(key))
    parts = []
    for name, label in QUALIFIERS.items():
        value = row.get(name)
        if value is None or name in skip:
            continue
        value = context_label(value)
        if unit and name in ("uncertainty", "tolerance") and type(value) in (int, float):
            value = f"{value} {unit}"
        parts.append(f"{label} {value}")
    return shown + (f" ({'; '.join(parts)})" if parts else "")


def percentage(done, total):
    """A share with one decimal. Only a complete count gives 100.0%, and only an empty one gives 0.0%."""
    shown = f"{done / total:.1%}"
    return ">99.9%" if shown == "100.0%" and done < total else "<0.1%" if shown == "0.0%" and done else shown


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


def pipeline(data, *, structured=False, locator="pipeline.data"):
    """Count distinct supported items per stage against the corresponding population."""
    rows = []
    pending_by_operation = {row["operation"]: row for row in pipeline_pending(data)}
    for index, step in enumerate(entries(data["steps"])):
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
                percent = percentage(len(done), total)
        pending = pending_by_operation.get(operation)
        if pending:
            value += " · Pending: " + ", ".join(pending["items"])
            pending["locator"] = f"{locator}.steps[{index}].population"
        rows.append([operation, location, value, ratio, percent])
    rendered = table(
        [
            "Operation",
            "Output location",
            "Count and denominator",
            "Ratio",
            "Percentage",
        ],
        rows,
    )
    pending = list(pending_by_operation.values())
    result = dict(markdown=rendered, pending=pending)
    return result if structured else rendered


def pipeline_pending(data):
    """Return exact population differences in supplied order."""
    pending = []
    for step in entries(data["steps"]):
        population = step["population"]
        if population is None:
            continue
        completed = set(names(step["done"]))
        population_ids = list(dict.fromkeys(names(population)))
        pending_items = [ident for ident in population_ids if ident not in completed]
        if pending_items:
            pending.append(dict(operation=text(step["operation"]), unit=text(step["unit"]),
                                count=len(pending_items), items=pending_items,
                                locator="steps.population"))
    return pending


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
    # TODO: the code after this check must handle the missing value
    check_warning(source != path, "cache path equals source")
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
    statements = data.get("statements") or []
    # One statement repeats the answer with its uncertainty, conditions and other limits.
    reply = statements[0]["text"] if len(statements) == 1 else replies[0]
    result = f"{question} — {text(reply)} ({source})"
    if len(statements) > 1:
        result += ". Statements of the sources: " + "; ".join(
            f"{text(row['text'])} ({text(row['source'])})" for row in statements) + "."
        if data.get("uncertainty_covers_difference"):
            result += " The stated uncertainties cover the difference of the values."
    return result


def _original_sources(sources):
    """The count of the original publications behind the pins, and each group of distinct pins with one original.

    A passage and its original provision, two revisions and two editions have one original. The count can separate two
    editions only by a stated publication: _without_publication gives the pins that name none."""
    exact = [digest(source) for source in sources]
    links = [(exact.index(key), index, "same record") for index, key in enumerate(exact) if exact.index(key) != index]
    groups = lineage.originals(sources, links)
    return len(groups), [group for group in groups if len({exact[index] for index in group["members"]}) > 1]


def _without_publication(sources):
    """The positions of the pins that name no publication. Two of them can be editions of one publication."""
    return [index for index, source in enumerate(sources) if not lineage.states_publication(source)]


def _stated(row):
    """The claim of a provision with its unit, in the notation of the source."""
    return text(str(row["claim"])) + (" " + text(row["unit"]) if row.get("unit") else "")


def _claim_relation(first, other):
    """Compare two provisions: equal, covered (their uncertainties hold the difference), different, dimension or unit."""
    if _stated(first) == _stated(other):
        return "equal"
    relation = operations.claim_relation(first, other)
    if relation == "different" and all(type(row["claim"]) in (int, float) for row in (first, other)):
        pair = [dict(value=row["claim"], unit=row.get("unit") or "", **(
            {"uncertainty": row["uncertainty"]} if type(row.get("uncertainty")) in (int, float)
            and 0 <= row["uncertainty"] < math.inf else {}))
            for row in (first, other)]
        if values_agree(*pair):
            return "covered"
    return relation


def _disputed(rows):
    """The claims of an open question, each with its pin."""
    return [dict(claim=_stated(row), pin=row.get("pin"),
                 **({"numeric": True} if type(row["claim"]) in (int, float) else {}),
                 **({"statement": quantity_text(row, key="claim")} if quantity_text(row, key="claim") != _stated(row) else {}))
            for row in rows]


def _claims_readable(rows):
    """True when each provision holds one claim that the report can show."""
    try:
        return type(rows) in (list, tuple) and all(
            type(row) is dict and type(row.get("claim")) in (str, int, float) and _stated(row) for row in rows)
    except ValueError:
        return False


def answers_from_evidence(questions, evidence, *, procedure_revision=None):
    """Project named source claims to answers and retain unresolved evidence gaps."""
    require(type(questions) is list, "questions: expected a list")
    require(type(evidence) is list, "required evidence: expected a list")
    rows = {}
    duplicate_requirements = set()
    for row in evidence:
        if type(row) is dict and isinstance(row.get("id"), str) and row["id"].strip() and printable(row["id"]):
            ident = text(row["id"])
            if ident in rows:
                duplicate_requirements.add(ident)
            else:
                rows[ident] = row
    question_counts = Counter(
        row["id"] for row in questions if type(row) is dict and isinstance(row.get("id"), str)
        and row["id"].strip() and printable(row["id"])
    )
    results, sections = [], []
    for index, question in enumerate(questions):
        if (type(question) is not dict or question.keys() != {"id", "question", "evidence_requirement"}
                or not all(isinstance(question.get(key), str) for key in ("id", "question", "evidence_requirement"))):
            results.append(dict(id=f"question-{index + 1}", status="UNKNOWN",
                                reason=f"questions[{index}] lacks a valid id, question or evidence requirement"))
            continue
        try:
            ident, wording, requirement = (text(question[key]) for key in ("id", "question", "evidence_requirement"))
        except ValueError:
            results.append(dict(id=f"question-{index + 1}", status="UNKNOWN",
                                reason=f"questions[{index}] contains an empty required value"))
            continue
        record = rows.get(requirement)
        base = dict(id=ident, question=wording, evidence_requirement=requirement,
                    procedure_revision=procedure_revision)
        if question_counts[ident] > 1:
            results.append(dict(base, status="UNKNOWN", reason="duplicate question ID"))
            continue
        if requirement in duplicate_requirements:
            results.append(dict(base, status="UNKNOWN",
                                reason="duplicate evidence receipts for requirement"))
            continue
        if not record or record.get("status") != "PASS":
            lookup = record.get("next_lookup") if record else None
            safe_lookup = ({"tool": lookup["tool"]} if type(lookup) is dict
                           and isinstance(lookup.get("tool"), str)
                           and re.fullmatch(r"[a-z][a-z0-9_]*", lookup["tool"]) else None)
            state_reasons = {
                "DENIED": "source access was denied",
                "FAIL": "the evidence requirement failed",
                "PENDING": "the evidence operation is pending",
                "STALE": "the evidence receipt is stale",
                "UNKNOWN": "matching evidence receipt unavailable",
                "BLOCKED": "required evidence is unavailable",
            }
            status = record.get("status", "UNKNOWN") if record else "UNKNOWN"
            if not isinstance(status, str) or not re.fullmatch(r"[A-Z_]{1,32}", status):
                status = "UNKNOWN"
            recorded_reason = record.get("reason") if record else None
            held = record.get("provisions") if status == "CONFLICT" else None
            claimed = [row for row in held if type(row) is dict and row.get("claim") is not None] if type(held) in (list, tuple) else []
            safe_reason = (recorded_reason if isinstance(recorded_reason, str) and recorded_reason.strip()
                           and printable(recorded_reason) and not PRIVATE_PATH.search(recorded_reason)
                           else None)
            results.append(dict(base, status=status,
                                reason=safe_reason or state_reasons.get(status, "matching evidence receipt unavailable"),
                                next_lookup=safe_lookup,
                                **({"claims": _disputed(claimed)} if claimed and _claims_readable(claimed) else {})))
            continue
        provisions = record.get("provisions", ())
        if type(provisions) not in (list, tuple) or any(type(row) is not dict for row in provisions):
            results.append(dict(base, status="UNKNOWN", reason="evidence provisions are malformed"))
            continue
        claim_rows = [row for row in provisions if row.get("claim") is not None]
        if any(type(row["claim"]) not in (str, int, float) or type(row.get("pin", {})) is not dict
               or (type(row["claim"]) is float and not math.isfinite(row["claim"]))
               or ("unit" in row and (not isinstance(row["unit"], str) or not row["unit"].strip()))
               for row in claim_rows):
            results.append(dict(base, status="UNKNOWN", reason="evidence claim or pin is malformed"))
            continue
        if not _claims_readable(claim_rows):
            results.append(dict(base, status="UNKNOWN", reason="evidence claim is blank or malformed"))
            continue
        relations = {_claim_relation(first, other)
                     for position, first in enumerate(claim_rows) for other in claim_rows[position + 1:]}
        if relations & {"different", "dimension"}:
            results.append(dict(base, status="CONFLICT", claims=_disputed(claim_rows),
                                reason="contradictory applicable provisions"
                                + ("; the units measure two quantities" if "dimension" in relations else "")))
            continue
        if "unit" in relations:
            results.append(dict(base, status="UNKNOWN", claims=_disputed(claim_rows),
                                reason="the claims cannot be compared, because one of them states no unit"))
            continue
        if not claim_rows:
            results.append(dict(base, status="UNKNOWN", reason="verified provision lacks one named claim field"))
            continue
        claim, provisions = _stated(claim_rows[0]), claim_rows
        pins, sources, locators = [], [], []
        for provision in provisions:
            pin = provision.get("pin", {})
            linked = provision.get("provision_pin", pin.get("provision_pin", pin))
            if not isinstance(linked, dict):
                break
            values = [linked.get(key) for key in ("edition_id", "locator")]
            if (not any(values) or any(v is not None and (
                    not printable(v) or not v.strip()) for v in values)):
                break
            pins.append(pin)
            publication = provision.get("publication")
            sources.append(dict(pin, provision_pin=linked, **({"publication": publication} if publication else {})))
            locators.append(", ".join(v for v in values if v))
        if len(pins) != len(provisions):
            results.append(dict(base, status="UNKNOWN", reason="verified claim lacks an edition or locator"))
            continue
        locator = " · ".join(dict.fromkeys(locators))
        support = {}
        if len(pins) > 1:
            count, repeated = _original_sources(sources)
            support = dict(supporting_pins=pins, corroboration=count)
            if repeated:
                support["repeated_sources"] = [dict(pins=group["members"], reasons=group["reasons"],
                                                    uncertain=group["uncertain"]) for group in repeated]
            unknown = _without_publication(sources)
            if unknown and count > 1:
                support["lineage_unknown"] = unknown
        statements = {}
        for provision, place in zip(provisions, locators):
            statements.setdefault(quantity_text(provision, key="claim"), {})[place] = None
        shown = ({} if list(statements) == [claim] else
                 dict(statements=[dict(text=value, source=" · ".join(places)) for value, places in statements.items()]))
        if "covered" in relations:
            shown["uncertainty_covers_difference"] = True
        results.append(dict(base, status="ANSWERED", answer=claim, source=locator, pin=pins[0],
                            **support, **shown))
        sections.append(dict(kind="answer", data=dict(question=wording, locator=locator, answers=[claim], **shown)))
    return results, sections


def comparison(data):
    """Compare two measurements at one identical stage with compatible semantics."""
    keys = "input operation format stage property unit conditions"
    left, right = data["left"], data["right"]
    if type(left) is not dict or type(right) is not dict:
        raise ValueError("comparison inputs are malformed")

    def side_text(value):
        if not isinstance(value, str):
            return "MISSING"
        if PRIVATE_VALUE.search(value):
            return "[withheld]"
        return value

    def public_locator(side):
        value = side.get("locator")
        if not isinstance(value, str) or PRIVATE_PATH.search(value):
            return "locator unavailable"
        return "locator withheld" if side_text(value) == "[withheld]" else value

    differences = []
    structured = []
    for field in keys.split():
        left_value, right_value = left.get(field), right.get(field)
        left_missing = not isinstance(left_value, str) or not left_value.strip()
        right_missing = not isinstance(right_value, str) or not right_value.strip()
        if left_missing or right_missing:
            left_locator = public_locator(left)
            right_locator = public_locator(right)
            differences.append(
                f"{field}: " + (f"left missing ({left_locator})" if left_missing else f"left {side_text(left_value)!r} ({left_locator})") + ", "
                + (f"right missing ({right_locator})" if right_missing else f"right {side_text(right_value)!r} ({right_locator})")
            )
            structured.append(dict(field=field,
                                   left="MISSING" if left_missing else side_text(left_value),
                                   right="MISSING" if right_missing else side_text(right_value)))
        elif text(left_value) != text(right_value):
            differences.append(
                f"{field}: left {side_text(left_value)!r} ({public_locator(left)}), "
                f"right {side_text(right_value)!r} ({public_locator(right)})"
            )
            structured.append(dict(field=field, left=side_text(left_value), right=side_text(right_value)))
    if differences:
        measured = (
            f"Observed values: left {side_text(str(left.get('value', 'MISSING')))} "
            f"{side_text(left.get('unit'))} at {side_text(left.get('stage'))} "
            f"({public_locator(left)}), right {side_text(str(right.get('value', 'MISSING')))} "
            f"{side_text(right.get('unit'))} at {side_text(right.get('stage'))} "
            f"({public_locator(right)})."
        )
        differences.append(measured)
        error = ValueError("comparison scope differs")
        error.differences = differences
        error.structured_differences = structured
        raise error
    basis = labels(left, keys)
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
        output.append([tool, owner, locator, quantity_text(side, skip=("unit", "conditions", "scope"))])
    # TODO: the code after this check must handle the missing value
    check_warning(output[0][:2] != output[1][:2], "indistinguishable comparison routes")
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


# Unit: (dimension, factor to the base unit, offset in the base unit). kb/units.py holds the exact values and their sources.
UNITS = {name: (dimension, float(factor), float(offset)) for name, (dimension, factor, offset) in units.UNITS.items()}


def in_base_unit(value, unit, uncertainty=0):
    """Return (dimension, value, uncertainty) in the base unit. An unknown unit is its own dimension."""
    dimension, factor, offset = UNITS.get(unit, (unit, 1, 0))
    return dimension, value * factor + offset, uncertainty * factor


BASE_UNITS = {}
for _name, (_dimension, _factor, _offset) in units.UNITS.items():
    if _factor == 1 and _offset == 0:
        BASE_UNITS.setdefault(_dimension, _name)


def comparison_value(row):
    """Convert both the value and the half range. Offsets affect only the value.

    A claim without an uncertainty gives the range of its value alone. The caller names this claim."""
    unit = row["unit"]
    dimension, factor, offset = UNITS.get(unit, (unit, 1, 0))
    value = Decimal(str(row["value"]))
    spread = Decimal(str(row.get("uncertainty") or 0))
    if units.UNITS.get(unit) == units.UNITS["degF"]:
        return "K", (value - 32) * 5 / 9 + Decimal("273.15"), spread * 5 / 9
    scale = Decimal(str(factor))
    return (BASE_UNITS[dimension] if unit in UNITS else unit,
            value * scale + Decimal(str(offset)), spread * scale)


def values_agree(first, other):
    """Compare stated intervals with at most a floating-point rounding step."""
    (unit, a, ua), (second, b, ub) = map(comparison_value, (first, other))
    rounding = max((Decimal(str(math.ulp(float(v)))) for v in (a, b) if math.isfinite(float(v))),
                   default=Decimal(0)) if any(type(r["value"]) is float for r in (first, other)) else 0
    return unit == second and abs(a - b) <= ua + ub + rounding


BASIS_DIFFERS = "claim applicability or quantity basis differs; interpretation remains open"


def _basis_difference(bases, rows):
    """Name the fields that differ, and each unit that the table of units does not hold."""
    differs = [name for name, values in zip(("quantity", "unit", "scope", "conditions", "datum"), zip(*bases))
               if len(set(values)) > 1]
    used = list(dict.fromkeys(row["unit"] for row in rows))
    unknown = [unit for unit in used if unit not in UNITS] if "unit" in differs else []
    detail = f"The claims differ in {', '.join(differs)}."
    if "unit" in differs:
        detail += f" The units are {', '.join(used)}."
    if unknown:
        detail += f" The table of units does not hold {', '.join(unknown)}, so the comparison converts no value of it."
    return dict(differs=differs, detail=detail, **({"unknown_units": unknown} if unknown else {}))


def compare_investigation_claims(claims):
    """Compare registered numeric claims only when their full basis matches.

    Units of one dimension are converted for the comparison, and each claim keeps its source value and unit. The
    optional field uncertainty is a half range in the unit of the claim. The optional fields grade, grade_basis,
    edition and issued stay with the claim. Two claims that disagree both stay in the result.
    """
    require(type(claims) is list, "investigation claims: expected a list")
    normalized = []
    seen = set()
    for index, claim in enumerate(claims):
        require(type(claim) is dict, f"investigation claims[{index}]: expected an object")
        ident = text(claim.get("id"))
        require(ident not in seen, "duplicate investigation claim ID")
        seen.add(ident)
        value = claim.get("value")
        require(type(value) in (int, float) and math.isfinite(value),
                f"investigation claim {ident}: expected a finite numeric value")
        quantity, unit = text(claim.get("quantity")), text(claim.get("unit"))
        applicability = claim.get("applicability")
        require(type(applicability) is dict, f"investigation claim {ident}: applicability is missing")
        scope, conditions = text(applicability.get("scope")), text(applicability.get("conditions"))
        source = claim.get("source")
        require(type(source) is dict and all(isinstance(source.get(key), str) and source[key].strip()
                                              for key in ("kind", "id", "locator"))
                and (source.get("revision") is not None or source.get("digest") is not None),
                f"investigation claim {ident}: pinned source is missing")
        impact = claim.get("impact", "unknown")
        require(isinstance(impact, str) and impact.strip() and printable(impact),
                f"investigation claim {ident}: impact is malformed")
        uncertainty = claim.get("uncertainty")
        require(uncertainty is None or type(uncertainty) in (int, float) and 0 <= uncertainty < math.inf,
                f"investigation claim {ident}: expected a finite uncertainty of zero or more")
        normalized.append(dict(id=ident, value=value, unit=unit, quantity=quantity,
                               applicability=dict(scope=scope, conditions=conditions),
                               source=source, impact=impact,
                               **({"datum": text(claim["datum"])} if "datum" in claim else {}),
                               **{key: claim[key] for key in ("uncertainty", "tolerance", "samples", "grade", "grade_basis", "edition", "issued")
                                  if key in claim}))

    conflicts, gaps, differences = [], [], []
    bases = {}
    converted = {}
    for row in normalized:
        unit, converted[row["id"]], _ = comparison_value(row)
        basis = (row["quantity"], unit, row["applicability"]["scope"],
                 row["applicability"]["conditions"], row.get("datum"))
        bases.setdefault(basis, []).append(row)
    if len(bases) > 1:
        gaps.append(dict(reason=BASIS_DIFFERS, **_basis_difference(bases, normalized),
                         claim_ids=[row["id"] for row in normalized],
                         impact="; ".join(dict.fromkeys(row["impact"] for row in normalized))))
    for basis, rows in bases.items():
        for index, first in enumerate(rows):
            for other in rows[index + 1:]:
                if not values_agree(first, other):
                    same_unit = first["unit"] == other["unit"]
                    values = ([first["value"], other["value"]] if same_unit else
                              [format(converted[item["id"]], "f") for item in (first, other)])
                    conflicts.append(dict(claim_ids=[first["id"], other["id"]],
                                          values=values, unit=first["unit"] if same_unit else basis[1],
                                          quantity=basis[0],
                                          applicability=dict(scope=basis[2], conditions=basis[3]),
                                          sources=[first["source"], other["source"]],
                                          impact="; ".join(dict.fromkeys((first["impact"], other["impact"])))))
                elif converted[first["id"]] != converted[other["id"]]:
                    differences.append(dict(claim_ids=[first["id"], other["id"]], values=[first["value"], other["value"]],
                                            units=[first["unit"], other["unit"]],
                                            uncertainties=[row.get("uncertainty") for row in (first, other)]))
    independent, repeated = _original_sources([row["source"] for row in normalized])
    unknown = _without_publication([row["source"] for row in normalized]) if independent > 1 else []
    compared = {row["id"] for rows in bases.values() if len(rows) > 1 for row in rows}
    unstated = [row["id"] for row in normalized if row["id"] in compared and row.get("uncertainty") is None]
    disposition = dict(status="CONFLICT" if conflicts else "UNKNOWN" if gaps else "PASS",
                       conflicts=conflicts, gaps=gaps,
                       independent_source_count=independent,
                       **({"repeated_sources": [dict(claim_ids=[normalized[index]["id"] for index in group["members"]],
                                                     reasons=group["reasons"], uncertain=group["uncertain"])
                                                for group in repeated]} if repeated else {}),
                       **({"lineage_unknown": [normalized[index]["id"] for index in unknown]} if unknown else {}),
                       **({"differences": differences} if differences else {}),
                       **({"uncertainty_unknown": unstated} if unstated else {}),
                       action=[dict(claim_id=row["id"], impact=row["impact"]) for row in normalized])
    return dict(typed_values=normalized,
                applicability=[dict(id=row["id"], **row["applicability"]) for row in normalized],
                disposition=disposition)


def investigation_summary(investigation, *, reader=False):
    """Render a stored parent investigation without changing its disposition."""
    require(type(investigation) is dict, "investigation: expected an object")
    required_groups = investigation.get("required_groups", [])
    children = investigation.get("children", [])
    missing_groups = investigation.get("missing_groups", [])
    disposition = investigation.get("disposition")
    require(type(required_groups) is list and type(children) is list and type(missing_groups) is list,
            "investigation groups, children and missing coverage must be lists")
    require(type(disposition) is dict and disposition.get("status") in ("PASS", "UNKNOWN", "CONFLICT"),
            "investigation disposition is missing or invalid")
    required_ids = [text(row.get("id")) for row in required_groups if type(row) is dict]
    child_ids = [text(row.get("id")) for row in children if type(row) is dict]
    missing_ids = [text(row.get("id")) for row in missing_groups if type(row) is dict]
    require(len(required_ids) == len(required_groups) and len(required_ids) == len(set(required_ids)),
            "investigation required group IDs are malformed or duplicated")
    require(len(child_ids) == len(set(child_ids)) and len(missing_ids) == len(set(missing_ids))
            and not set(child_ids).intersection(missing_ids)
            and set(child_ids).union(missing_ids) == set(required_ids),
            "investigation children and missing groups do not reconcile to required groups")
    blocks = [f"Investigation {text(investigation.get('id'))}: {disposition['status']}."]
    if reader:
        blocks = [{"PASS": "The investigation covers the requested evidence.",
                   "UNKNOWN": "The investigation lacks evidence for a decision.",
                   "CONFLICT": "The investigation found conflicting evidence."}[disposition["status"]]]
    decision_type = investigation.get("decision_type")
    if decision_type is not None:
        require(isinstance(decision_type, str) and decision_type in {
            "factual", "documentary", "comparative", "reconstruction", "failure", "design"
        },
                "investigation decision type is invalid")
        blocks.append(f"Selected research procedure: {text(decision_type)}.")
        transfer = investigation.get("transfer", {})
        require(type(transfer) is dict, "investigation transfer is malformed")
        for channel in ("numeric", "method"):
            item = transfer.get(channel, {})
            require(type(item) is dict and item.get("status") in {"AVAILABLE", "WITHHELD", "NONE"},
                    "investigation transfer status is missing or invalid")
            blocks.append(f"{channel.capitalize()} transfer: {text(item['status'])}; "
                          f"claims {', '.join(text(ident) for ident in item.get('claim_ids', [])) or 'none'}"
                          + (f"; {text(item['reason'])}" if item.get("reason") else "") + ".")
            for blocker in item.get("blocked_by", []):
                require(type(blocker) is dict, "investigation transfer blocker is malformed")
                blocks.append(f"{channel.capitalize()} transfer blocker: {text(blocker.get('kind'))}; "
                              f"groups {blocker.get('group_id', 'none')}; claims "
                              f"{', '.join(text(ident) for ident in blocker.get('claim_ids', [])) or 'none'}; "
                              f"{text(blocker.get('reason', blocker.get('impact', '')))}.")
    for group in required_groups:
        require(type(group) is dict, "investigation required group is malformed")
        uses = group.get("permitted_uses", [])
        require(type(uses) is list, "investigation permitted uses are malformed")
        blocks.append(f"Required group {text(group.get('id'))} asks {text(group.get('question_id'))}; "
                      f"scope: {text(group.get('scope'))}; permitted uses: "
                      f"{', '.join(text(use) for use in uses) or 'unspecified'}.")
    for child in children:
        require(type(child) is dict, "investigation child is malformed")
        child_status = text(child.get("status"))
        if reader:
            child_status = {"PASS": "evidence available", "UNKNOWN": "evidence incomplete",
                            "FAIL": "evidence check failed", "CONFLICT": "sources disagree"}.get(
                                child_status, child_status)
        blocks.append(f"Evidence group {text(child.get('id'))}: {child_status}.")
        for pin in child.get("provision_pins", []):
            require(type(pin) is dict, "investigation provision pin is malformed")
            pin = pin.get("pin", pin)
            require(type(pin) is dict, "investigation source pin is malformed")
            locator = pin.get("locator")
            if isinstance(locator, str) and locator.strip() and printable(locator):
                blocks.append(f"Evidence source: {_claim_place(pin)}.")
    for missing in missing_groups:
        require(type(missing) is dict, "investigation missing group is malformed")
        if not reader:
            blocks.append(f"Evidence group {text(missing.get('id'))}: {text(missing.get('status', 'UNKNOWN'))}.")
        for pin in missing.get("provision_pins", []):
            require(type(pin) is dict, "partial investigation provision pin is malformed")
            pin = pin.get("pin", pin)
            require(type(pin) is dict, "partial investigation source pin is malformed")
            locator = pin.get("locator")
            if isinstance(locator, str) and locator.strip() and printable(locator):
                blocks.append(f"Partial evidence source: {_claim_place(pin)}.")
        lookup = missing.get("next_lookup")
        tool = lookup.get("tool") if type(lookup) is dict else None
        blocks.append(f"Missing evidence group {text(missing.get('id'))}: {text(missing.get('reason'))}. "
                      f"Affects: {text(missing.get('impact', missing.get('affects', 'unknown')))}."
                      + (f" Next lookup: {text(tool)}." if tool else ""))
    for claim in investigation.get("typed_values", []):
        require(type(claim) is dict, "investigation typed value is malformed")
        basis = claim.get("applicability")
        require(type(basis) is dict, "investigation typed value applicability is malformed")
        blocks.append(f"Typed claim {text(claim.get('id'))}: {claim.get('quantity')} = "
                      f"{quantity_text(claim, skip=('scope', 'conditions'))}; scope {text(basis.get('scope'))}; "
                      f"conditions {text(basis.get('conditions'))}. "
                      f"Source: {_claim_place(claim.get('source'))}.")
    typed_ids = {row.get("id") for row in investigation.get("typed_values", []) if type(row) is dict}
    for claim in investigation.get("claims", []):
        require(type(claim) is dict, "investigation claim is malformed")
        if claim.get("id") in typed_ids:
            continue
        source = claim.get("source")
        locator = source.get("locator", "locator unavailable") if type(source) is dict else "locator unavailable"
        label = "Method-only source claim" if claim.get("use") == "method_only" else "Unstructured source claim"
        if reader:
            name = (source.get("title") or source.get("id")) if isinstance(source, dict) else None
            label = "Method precedent" if claim.get("use") == "method_only" else "Evidence"
            blocks.append(_sentences(f"**{label} from {name or 'an unidentified source'} ({text(locator)}).** "
                                     + text(claim.get("value"))))
        else:
            blocks.append(f"{label} {text(claim.get('id'))}: {text(claim.get('value'))} "
                          f"(locator {text(locator)}).")
    for conflict in disposition.get("conflicts", []):
        require(type(conflict) is dict, "investigation conflict is malformed")
        blocks.append(f"Material conflict between {', '.join(text(x) for x in conflict.get('claim_ids', []))}: "
                      f"{conflict.get('values')} {text(conflict.get('unit'))}; "
                      f"impact: {text(conflict.get('impact', 'unknown'))}.")
    units_of = {row.get("id"): row for row in investigation.get("typed_values", [])}
    for row in disposition.get("differences", []):
        require(type(row) is dict, "investigation value difference is malformed")
        pair = [quantity_text(dict(value=value, unit=unit, uncertainty=spread))
                for value, unit, spread in zip(row["values"], row["units"], row["uncertainties"])]
        cause = ("The stated uncertainties cover the difference."
                 if any(units_of.get(ident, {}).get("uncertainty") for ident in row["claim_ids"])
                 else "The difference is one rounding step of the stored numbers.")
        blocks.append(f"Claims {' and '.join(text(x) for x in row['claim_ids'])} differ: {' and '.join(pair)}. {cause}")
    if disposition.get("uncertainty_unknown"):
        blocks.append(f"Claims without a stated uncertainty: {', '.join(text(x) for x in disposition['uncertainty_unknown'])}. "
                      "The comparison uses the value of each one without a range.")
    for conflict in investigation.get("method_conflicts", []):
        require(type(conflict) is dict, "investigation method conflict is malformed")
        blocks.append(f"Method evidence conflict for {', '.join(text(x) for x in conflict.get('claim_ids', []))}: "
                      f"{text(conflict.get('reason', 'source claims differ'))}; "
                      f"impact: {text(conflict.get('impact', 'unknown'))}.")
    for gap in disposition.get("gaps", []):
        require(type(gap) is dict, "investigation gap is malformed")
        blocks.append(f"Interpretation gap: {text(gap.get('reason'))}; "
                      f"impact: {text(gap.get('impact', 'unknown'))}." + (f" {text(gap['detail'])}" if gap.get("detail") else ""))
    for action in disposition.get("action", []):
        require(type(action) is dict, "investigation action impact is malformed")
        blocks.append(f"Action impact for {text(action.get('claim_id'))}: {text(action.get('impact', 'unknown'))}.")
    return "\n\n".join(blocks)


def _claim_place(pin):
    """The publication, edition and locator of a claim. A private path stays out of the text."""
    pin = pin if type(pin) is dict else {}
    locator = pin.get("locator")
    if not isinstance(locator, str):
        place = "locator unavailable"
    else:
        place = "locator withheld" if PRIVATE_PATH.search(locator) else text(locator)
    named = [f"{label}{pin[key]}" for key, label in (("title", ""), ("edition_id", "edition "))
             if isinstance(pin.get(key), str) and printable(pin[key]) and not PRIVATE_PATH.search(pin[key])]
    if not named:
        ident = pin.get("id")
        if isinstance(ident, str) and printable(ident) and not PRIVATE_PATH.search(ident):
            named.append(ident)
    revision = pin.get("revision")
    if not pin.get("edition_id") and type(revision) in (str, int):
        revision = str(revision)
        if printable(revision) and not PRIVATE_PATH.search(revision):
            named.append(f"revision {revision}")
    return ", ".join([*named, place])


def investigation_question_notes(question_results):
    """Show each claim of an open question with its source. A difference of wording is no numeric contradiction."""
    notes = []
    for row in question_results:
        claims = row.get("claims", [])
        if row.get("status") == "ANSWERED" or not claims:
            continue
        if all(claim.get("numeric") for claim in claims):
            notes.append(f"Values of the sources for {text(row.get('id'))}: " + "; ".join(
                f"{text(claim.get('statement') or claim.get('claim'))} ({_claim_place(claim.get('pin'))})" for claim in claims) + ".")
            continue
        notes.append(f"Text claims for {text(row.get('id'))} differ; the text alone does not establish a physical contradiction.")
        notes += [f"Original claim: {text(claim.get('claim'))} ({_claim_place(claim.get('pin'))})." for claim in claims]
    return "\n\n".join(notes)


def capabilities(data):
    rows = []
    for item in entries(data["items"]):
        row = labels(item, "name owner input operation output reuse locator")
        require(row[5] in ("direct", "algorithm", "procedure"), "identify reuse type")
        rows.append(row)
    # TODO: the code after this check must handle the missing value
    check_warning(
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
        # TODO: the code after this check must handle the missing value
        check_warning(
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


def claim(data, *, structured=False):
    notes, complete = [], True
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
            found = data["contradiction"]
            notes.append((f"Contradiction — {text(found)}." if isinstance(found, str) else
                          "Contradiction — the record states one without its content.") + f" Resolution: {data['resolution']}.")
            complete = data["resolution"] != "uncertain"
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
        notes.append(f"Lookup — {scope}: {status}.")
        if status != "complete":
            fallback, original = labels(data["lookup"], "fallback original")
            notes[-1] += f" Fallback: {fallback}. Original: {original}."
            complete = False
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
    markdown = "\n\n".join([f"{prefix}{subject} — {answer} ({locator})", *notes])
    return dict(markdown=markdown, complete=complete) if structured else markdown


def completion(data):
    """Only explicit pass receipts fulfill dependencies. Keep open items visible."""
    tasks = entries(data["tasks"])
    keys = unique([t["name"] for t in tasks])
    checks = data["checks"]
    rows = []
    missing = {}
    def check_label(check):
        value = checks.get(check, "MISSING")
        state = "record missing" if check not in checks else f"recorded {text(value)}"
        return f"{check} ({state})"
    for task in tasks:
        depends = unique(entries(task["requires"]))
        gaps = [k for k in depends if checks.get(k) != "PASS"]
        if gaps:
            missing[task["name"]] = gaps
        rows.append([task["name"], "OPEN" if gaps else "DONE",
                     ", ".join(check_label(check) for check in gaps) or "–"])
    endpoint_order = unique(entries(data["endpoint"]))
    endpoint = set(endpoint_order)
    absent = [name for name in endpoint_order if name not in set(keys)]
    rows.extend([[f"Endpoint {name}", "OPEN", "task record missing"] for name in absent])
    explanations = []
    for task in tasks:
        for check in missing.get(task["name"], []):
            value = checks.get(check, "MISSING")
            state = "record missing" if check not in checks else f"recorded {text(value)}"
            explanations.append(f"{task['name']} requires {check} ({state})")
    explanations.extend(f"Endpoint {name} has no task record" for name in absent)
    markdown = table(["Operation", "Result", "Missing checks"], rows)
    return dict(
        markdown=markdown,
        open_checks=missing,
        missing_outputs=absent,
        pending=explanations,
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
    functional = result["functional_context"]
    lines = [f"- {name}: " + ", ".join(f"{condition_text(row['value'])} ({row['source']})" for row in rows)
             for name, rows in functional["competing"].items()]
    lines += [f"- {name}: no source states a value" for name in functional["missing"] if name not in functional["competing"]]
    lines += [f"- {row['field']}: the value of {row['source']} has an unsupported type, and the plan does not use it"
              for row in functional.get("unread", ())]
    if lines:
        blocks.append("**Conditions with different values or without a value**\n\n" + "\n".join(lines))
    for unavailable in result["unavailable"]:
        blocks.append(
            f"**{unavailable['id']}** requires {unavailable['prerequisite']}."
        )
    recommendation = result["recommendation"]
    if recommendation["route_id"]:
        blocks.append(
            f"**Recommendation** · {recommendation['route_id']}. "
            f"{recommendation['reason']} The recommendation changes when this condition holds: {recommendation['change_condition']}"
        )
    else:
        blocks.append(recommendation["reason"])
    if result["revision_conflict"]:
        blocks.append(f"**Route revision conflict** · {result['revision_conflict']}.")
    if result["proposed_method"]:
        blocks.append(result["proposed_method"]["method"])
    return dict(markdown="\n\n".join(blocks), plan=result,
                complete=bool(alternatives) and not lines and not result["revision_conflict"])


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


def decision(data):
    """Render recorded decisions with the owner, the reasons and the order of each used tool receipt.

    `items` holds receipts with a name and a sequence. An absent sequence gives the order unknown.
    """
    rows = entries(data["decisions"])
    held = data.get("items", [])
    require(type(held) is list, "decision items: expected a list")
    receipts = {}
    for item in held:
        receipts.setdefault(text(item.get("name")), []).append(item)
    lines, records, complete = [], [], True
    for row in rows:
        ident, owner = text(row.get("id")), row.get("owner")
        reasons = row.get("reasons") or []
        require(type(reasons) is list and type(row.get("uses", [])) is list, f"decision {ident}: expected lists of reasons and uses")
        uses = []
        for name in row.get("uses", []):
            found = receipts.get(text(name), [])
            first, second = (found[0].get("sequence") if len(found) == 1 else None), row.get("sequence")
            known = type(first) is int and type(second) is int and first != second
            order = "unknown" if not known else "before the action" if first < second else "after the action"
            uses.append(dict(name=name, order=order))
            complete = complete and order == "before the action"
        records.append(dict(id=ident, owner=owner, reasons=reasons, uses=uses))
        complete = complete and bool(owner) and bool(reasons)
        lines.append(f"**Decision {ident}.** {text(row.get('statement')) if row.get('statement') else 'Statement: not recorded.'}")
        lines.append(f"- Owner: {text(owner) if owner else 'not recorded'}")
        lines.append(f"- Reasons: {'; '.join(map(text, reasons)) or 'not recorded'}")
        lines += [f"- Receipt {row['name']}: {row['order']}" + (
            "; the record of one of them states no sequence, or the name has no single receipt" if row["order"] == "unknown" else "")
            for row in uses]
    return dict(markdown="\n".join(lines), decisions=records, complete=complete)


def receipts(data):
    """Join the receipts of one identity: the count, the conflict of two writers or two digests, and the receipt that recovers it."""
    rows = entries(data.get("receipts"))
    groups, unnamed = {}, []
    for row in rows:
        ident = row.get("identity")
        if ident is None:
            unnamed.append(row)
        else:
            groups.setdefault(text(ident), []).append(row)
    lines, records = [], []
    stated = lambda row, name: text(row[name]) if row.get(name) is not None else "not recorded"
    complete = lambda row: isinstance(row.get("state"), str) and row["state"].strip().casefold() == "complete"
    for ident, found in groups.items():
        differs = [name for name in ("writer", "digest") if len({text(row[name]) for row in found if row.get(name) is not None}) > 1]
        ordered = sorted(found, key=lambda row: row["sequence"]) if all(type(row.get("sequence")) is int for row in found) else []
        ready = [place for place, row in enumerate(ordered) if complete(row)]
        recovery = later = None
        last = ordered[ready[-1]] if ready else None
        if last and any(row.get("state") is not None and not complete(row) and row["sequence"] < last["sequence"] for row in ordered):
            recovery, later = last, [row for row in ordered if row["sequence"] > last["sequence"]]
        records.append(dict(identity=ident, receipts=found, conflict=bool(differs), recovery=recovery))
        lines.append(f"**Identity {ident}.** 1 identity, {len(found)} {'receipt' if len(found) == 1 else 'receipts'}.")
        for row in found:
            more = [f"{name} {public_value(row[name], name)}" for name in ("sequence", "digest", "locator") if row.get(name) is not None]
            lines.append(f"- Writer {stated(row, 'writer')}: state {stated(row, 'state')}{' (' + ', '.join(more) + ')' if more else ''}")
        if differs:
            lines.append(f"- Conflict: the receipts of {ident} name more than one {' and more than one '.join(differs)}.")
        if recovery:
            lines.append(f"- Recovery: the receipt of writer {stated(recovery, 'writer')} with sequence {recovery['sequence']} recovers {ident}.")
            if later:
                lines.append(f"- After the recovery: {'; '.join('writer ' + stated(row, 'writer') + ', state ' + stated(row, 'state') for row in later)}.")
        else:
            lines.append(f"- No receipt recovers {ident}." + (
                " A receipt states no sequence, so their order is unknown." if len(found) > 1 and not ordered else ""))
    if unnamed:
        lines.append(f"Receipts without an identity: {len(unnamed)}. The report joins them with no other receipt.")
    if groups:
        lines.append(f"The receipts of {', '.join(groups)} give no permission for a transfer or an import.")
    return dict(markdown="\n".join(lines), identities=records, authority="NONE",
                **({"without_identity": unnamed} if unnamed else {}),
                complete=not unnamed and not any(row["conflict"] for row in records))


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
        decision,
        receipts,
    )
}


ASSESSMENT = {"OPEN", "PASS", "FAIL", "UNKNOWN", "NOT_APPLICABLE"}
TOLERANCE = {"UNDEFINED", "DEFINED", "NOT_APPLICABLE"}
STAGE = {"OPEN", "PENDING", "READY", "RUNNING", "CLAIMED", "DONE", "VERIFIED",
         "FAILED", "BLOCKED", "STOPPED", "CANCELLED", "UNKNOWN", "INTERRUPTED",
         "HANDED_OFF", "QUARANTINED", "STALE", "NOT_APPLICABLE"}
COMMON_FIELDS = {
    "scope": "text", "source": "pointer", "conditions": "context",
    "material_uncertainty": "text", "quotation": "text", "competing_evidence": "pointers",
    "claim_type": {"observation", "measurement", "calculation", "physical-assessment", "inspection",
                   "source-claim", "owner-decision", "executed-action", "model-interpretation",
                   "proposal", "diagnostic", "assumption", "inference", "rationale", "recommendation", "effect"},
}
VIEW_FIELDS = {
    "result": {
        "object": "text", "feature": "text", "quantity": "number", "unit": "text", "relationship": "text",
        "assessment.status": ASSESSMENT, "assessment.finding": "text", "assessment.source": "pointer",
        "assessment.object": "text", "assessment.feature": "text", "assessment.conditions": "context",
        "assessment.scope": "text", "assessment.unit": "text", "assessment.owner": "text",
        "tolerance.status": TOLERANCE, "tolerance.value": "number", "tolerance.range": "interval",
        "tolerance.unit": "text",
        "tolerance.source": "pointer", "tolerance.object": "text", "tolerance.feature": "text",
        "tolerance.conditions": "context", "tolerance.scope": "text", "tolerance.owner": "text",
    },
    "progress": {"receipt_id": "text", "stage": "text", "stage_state": STAGE,
                 "check_state": STAGE, "approval_state": STAGE, "next_intervention": "text"},
    "decision": {"option_id": "text", "alternatives": "options", "supporting_evidence": "pointers",
                 "owner": "text", "owner_decision": "text", "authorized_changes": "texts",
                 "next_intervention": "text", "model_interpretation": "text"},
    "inspection": {"object": "text", "observed": "observation", "expected": "observation",
                   "unit": "text", "finding": "text"},
    "diagnostic": {"affected_input": "text", "failure_code": "text", "recovery_reference": "pointer",
                   "unaffected": "texts", "finding": "text"},
}
VIEW_SECTIONS = {
    "result": {"measurement", "result"}, "progress": {"progress"}, "decision": {"decision"},
    "inspection": {"inspection"}, "diagnostic": {"diagnostic"},
}
APPLICABILITY_FIELDS = ("object", "feature", "characteristic", "direction", "conditions", "scope",
                        "paired_revision", "rule_revision", "view", "datum", "frame",
                        "comparison_scope", "intended_claim", "owner")
for field in APPLICABILITY_FIELDS:
    rule = "context" if field == "conditions" else "text"
    if field not in COMMON_FIELDS:
        VIEW_FIELDS["result"].setdefault(field, rule)
    for group in ("assessment", "tolerance"):
        VIEW_FIELDS["result"].setdefault(f"{group}.{field}", rule)
ALL_FIELDS = {**COMMON_FIELDS, **{key: rule for fields in VIEW_FIELDS.values() for key, rule in fields.items()}}
GROUPS = {"assessment", "tolerance"}
DELIVERY_FIELDS = {
    "id", "subject", "function", "scope", "scope_role", "verdict", "evidence_status",
    "action", "identity", "conditions", "uncertainty", "recovery", "requirement",
    "permitted_operations", "scope_source", "region", "point_verdict", "technique", "rationale", "calculation_annex",
    "terms", "correction_steps",
    "deviation", "consequence", "method", "interfaces", "check", "alternatives",
    "recommendation", "conflict_policy", "evidence", "missing_facts", "conflict",
    "observation", "figure", "selection_policy", "reason", "retain", "continuation", "administration", "calculations", "notes",
    "flags", "excluded_alternatives", "open_alternatives",
}
DELIVERY_RULES = {key: "text" for key in DELIVERY_FIELDS | {"sources", "investigation_details", "survey", "images", "assumptions", "assembly_sequence", "units", "frame_definition", "hits_definition", "exclude"}}
DELIVERY_RULES["verdict"] = {*flags.RESULT, "OPEN"}
DELIVERY_RULES["scope_role"] = {"target", "deferred", "excluded", "reference", "control", "boundary"}
ALL_FIELDS = {**DELIVERY_RULES, **ALL_FIELDS}


def known(names, **parts):
    """The fields that a renderer reads. A part gives the fields of a nested record or of each record of a list."""
    return {**dict.fromkeys(names.split()), **parts}


SOURCE_FIELDS = ("kb kind id source locator title author issuer edition edition_id revision source_revision digest sha256 "
                 "date link document_id derived_from provision_pin publication claim_type owner statement")
OBSERVATION_FIELDS = known("value unit source " + " ".join(QUALIFIERS))
ROUTE_FIELDS = known("tool owner locator value input operation format stage property unit " + " ".join(QUALIFIERS))
# Each renderer, with the fields that it prints or checks. A report names each other field of a record.
SECTION_FIELDS = dict(
    dictionary=known("terms"),
    pipeline=known("", steps=known("operation location unit done population denominator")),
    inventory=known("database directory files local_targets register file_bytes with_entries with_text derivative rows tracking "
                    "register_path database_bytes inline_bytes text_bytes urls"),
    cache=known("project source path actor trigger created refresh lifetime", observations=known("operation input result")),
    bibliography=known("author year title edition language path pages task passage_language translation original translation_source"),
    answer=known("question locator answers statements uncertainty_covers_difference"),
    comparison=known("consequence", left=ROUTE_FIELDS, right=ROUTE_FIELDS),
    capabilities=known("required", items=known("name owner input operation output reuse locator sequence")),
    action=known("intent effects events authorized permitted plan_first private ignored tracked revision original preserve "
                 "retained decision delegated assignments writers coordinator prior_results changed_input role"),
    claim=known("subject kind answer locator evidence_class deferred resolution passage sheets contradiction alternative "
                "decision_source checker", observations=known("sheet region stroke original visible"),
                alternatives=known("name scale"), analogy=known("feature date source"),
                lookup=known("scope status fallback original"), helper=known("status output_digest result")),
    completion=known("endpoint checks", tasks=known("name requires")),
    planning=known("version project request_id revision purpose decision intended_result stop_condition claims conditions "
                   "criteria edit evidence input input_versions mandatory_stages procedures proposed_method required_method "
                   "required_route_kind review roles routes scope shared_stages"),
    stage_findings=known("stage source_records draft report"),
    decision=known("items", decisions=known("id statement owner reasons uses sequence")),
    receipts=known("", receipts=known("identity writer state locator digest sequence")),
)
OPTION_FIELDS = known("name id method reason limit limits feasible supported claim_ids method_claim_id constraint_claim_ids "
                      "calculated_detail travel")
OCCURRENCE_FIELDS = {
    **known("question question_type reference_requirements incomplete_evidence " + " ".join(sorted(DELIVERY_FIELDS))),
    "evidence": known(SOURCE_FIELDS + " claim claim_id origin use permitted_use quotation applicability warning reference "
                      "reference_issue reason derivation assumptions limits applicability_note datum unit"),
    "missing_facts": known("fact decision impact next_action"), "figure": known("name caption"),
    "recommendation": known("alternative basis"), "alternatives": OPTION_FIELDS,
    "excluded_alternatives": OPTION_FIELDS, "open_alternatives": OPTION_FIELDS,
    "scope_source": known(SOURCE_FIELDS),
}
CLAIM_FIELDS = known("id value unit quantity applicability source impact use permitted_use evidence_group question_id "
                     "origin quotation reference derivation assumptions warning limits reason applicability_note occurrence "
                     + " ".join(QUALIFIERS))
INVESTIGATION_FIELDS = known(
    "id question_id decision_type procedure_revision required_groups children missing_groups applicability disposition "
    "evidence_handoff transfer method_conflicts evidence_status research_procedure", typed_values=CLAIM_FIELDS, claims=CLAIM_FIELDS)


def unplaced(record, fields, path=""):
    """Each supplied field that no renderer reads, with its path and value. The function refuses no record."""
    found = []
    if type(record) is list:
        for index, item in enumerate(record):
            found += unplaced(item, fields, f"{path}[{index}]")
    elif type(record) is dict:
        for key, value in record.items():
            where = f"{path}.{key}" if path else str(key)
            if key not in fields:
                found.append(dict(field=where, value=value))
            elif fields[key]:
                found += unplaced(value, fields[key], where)
    return found


def public_value(value, field=""):
    """A supplied value as one line of text. A value with a path or an access value stays out of the text."""
    shown = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return "[withheld]" if PRIVATE_VALUE.search(shown) or ACCESS_VALUE.search(f"{field}: {shown}") else " ".join(shown.split())


def at(record, field):
    group, separator, leaf = field.partition(".")
    value = record.get(group)
    return value.get(leaf) if separator and isinstance(value, dict) else value if not separator else None


def source_pointer(value, locator):
    require(type(value) is dict, f"{locator}: expected source pointer")
    require(all(type(value.get(k)) is str and value[k].strip() and printable(value[k])
                for k in ("kind", "id", "locator")), f"{locator}: source requires kind, ID and locator")
    revision = value.get("revision")
    matched = (
        type(revision) is int and revision >= 0
        or type(revision) is str and bool(revision.strip()) and printable(revision)
        or type(value.get("digest")) is str and re.fullmatch(r"[a-f0-9]{64}", value["digest"])
    )
    # TODO: the code after this check must handle the missing value
    check_warning(matched, f"{locator}: source requires a revision or SHA-256 digest")
    if "digest" in value:
        require(type(value["digest"]) is str and re.fullmatch(r"[a-f0-9]{64}", value["digest"]),
                f"{locator}.digest: expected SHA-256")
    return value


def validate_field(rule, value, locator):
    try:
        if isinstance(rule, set):
            require(type(value) is str and value in rule, "invalid state or claim type")
        elif rule == "text":
            text(value)
        elif rule == "number":
            require(type(value) in (float, int) and float("-inf") < value < float("inf"),
                    "expected finite number")
        elif rule == "context":
            if type(value) is dict:
                require(value and all(type(v) in (str, int, float, bool) for v in value.values()),
                        "expected named operating conditions")
                for name, item in value.items():
                    text(name)
                    text(str(item))
            else:
                text(value)
        elif rule == "pointer":
            source_pointer(value, locator)
        elif rule == "interval":
            require(type(value) is dict, "expected an explicit interval")
            feature_tolerance_logic()["interval"](value)
        elif rule in {"texts", "pointers", "options"}:
            require(type(value) is list, "expected list")
            if rule == "options":
                require(value, "supply at least one decision alternative")
            for i, item in enumerate(value):
                item_locator = f"{locator}[{i}]"
                if rule == "pointers":
                    source_pointer(item, item_locator)
                elif rule == "options":
                    require(type(item) is dict and type(item.get("id")) is str, "expected option ID")
                    text(item["id"])
                    if "description" in item:
                        text(item["description"])
                    for name in ("supporting_evidence", "competing_evidence"):
                        if name in item:
                            validate_field("pointers", item[name], f"{item_locator}.{name}")
                else:
                    text(item)
        elif rule == "observation":
            require(type(value) is dict and type(value.get("value")) in (str, float, int),
                    "expected observed or expected fact")
            text(str(value["value"]))
            if value.get("unit") is not None:
                text(value["unit"])
            if value.get("source") is not None:
                source_pointer(value["source"], f"{locator}.source")
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(f"{locator}: {error}") from error


def visibility_rules(value, locator, fields):
    require(type(value) is list, f"{locator}: expected visibility array")
    for i, row in enumerate(value):
        where = f"{locator}[{i}]"
        require(type(row) is dict and {"field", "action"} <= row.keys()
                and row.keys() <= {"field", "action", "when"}, f"{where}: invalid visibility rule")
        field = row["field"]
        require(type(field) is str and (field in fields or field in GROUPS and
                any(key.startswith(field + ".") for key in fields)), f"{where}.field: unknown field {field!r}")
        require(row["action"] in ("show", "hide"), f"{where}.action: expected show or hide")
        if "when" in row:
            condition = row["when"]
            require(type(condition) is dict and condition.keys() == {"field", "equals"},
                    f"{where}.when: expected field and equals")
            key, expected = condition["field"], condition["equals"]
            require(type(key) is str and isinstance(fields.get(key), set), f"{where}.when.field: expected enum field")
            require(type(expected) is str and expected in fields[key],
                    f"{where}.when.equals: invalid enum value {expected!r}")
    return value


def validate_settings(value, scope):
    keys = {"version", "visibility"} | ({"reports"} if scope == "project" else set())
    require(type(value) is dict and type(value.get("version")) is int and value["version"] == 1
            and "visibility" in value and value.keys() <= keys, f"{scope}: invalid visibility settings")
    visibility_rules(value["visibility"], f"{scope}.visibility", ALL_FIELDS)
    reports = value.get("reports", {})
    require(type(reports) is dict, f"{scope}.reports: expected report map")
    for name, row in reports.items():
        text(name)
        locator = f"{scope}.reports[{name!r}]"
        require(type(row) is dict and row.keys() == {"visibility"}, f"{locator}: expected visibility")
        visibility_rules(row["visibility"], f"{locator}.visibility", ALL_FIELDS)
    return value


def visibility_layers(request, settings, fields):
    settings = settings or {}
    require(type(settings) is dict and settings.keys() <= {"global", "project"}, "settings: unknown scope")
    layers = []
    for scope in ("global", "project"):
        if scope in settings:
            value = validate_settings(settings[scope], scope)
            layers.append(value["visibility"])
            if scope == "project" and request.get("report_id") in value.get("reports", {}):
                layers.append(value["reports"][request["report_id"]]["visibility"])
    layers.append(visibility_rules(request.get("visibility", []), "request.visibility", fields))
    return layers


def read_settings(store):
    """Load optional owner-owned visibility files without writing to the project or journal."""
    import os
    from pathlib import Path
    import stat
    from .state import unique_object

    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    require(root.is_absolute(), "global report visibility requires an absolute config directory")
    filename = "report-visibility.json"
    files = {"global": root / "engineering-skills" / filename,
             "project": store.project / ".engineering-skills" / filename}
    settings = {}
    for scope, path in files.items():
        try:
            require(path.resolve() == path, f"{scope}: unsafe report visibility path")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            continue
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == int(store.actor)
                    and not info.st_mode & 0o022, f"{scope}: unsafe report visibility ownership or permissions")
            try:
                value = json.load(stream, object_pairs_hook=unique_object)
            except (UnicodeError, ValueError) as error:
                raise ValueError(f"{scope}: invalid report visibility JSON") from error
            settings[scope] = validate_settings(value, scope)
    return settings


def project_fields(data, fields, layers, requested, protected, *, hidden=()):
    leaves = {}
    for key in fields:
        value = at(data, key)
        if value is None:
            continue
        shown = key not in hidden and (not requested or key in requested)
        for rules in layers:
            winner = None
            for row in rules:
                exact = row["field"] == key
                if not exact and row["field"] != key.partition(".")[0]:
                    continue
                condition = row.get("when")
                if condition and at(data, condition["field"]) != condition["equals"]:
                    continue
                if winner is None or exact >= winner[0]:
                    winner = (exact, row["action"])
            if winner is not None:
                shown = winner[1] == "show"
        if shown or key in requested or key in protected:
            leaves[key] = value
    return leaves


def source_label(source):
    pin = source.get("revision", source.get("digest"))
    return f"{source['id']} ({pin}), {source['locator']}"


def context_label(value):
    return ", ".join(f"{key} = {item}" for key, item in value.items()) if type(value) is dict else value


@lru_cache(maxsize=1)
def _language_checks():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    return runpy.run_path(str(root / "skills/engineering-controlled-language/check.py"))


def _available_language():
    try:
        return _language_checks()
    except (OSError, ImportError, SyntaxError):
        return None


def _editable_matches(value, pattern, kept=()):
    language = _available_language()
    if language is None:
        return []
    protected = language["quotation_spans"](value, kept) if kept else []
    inventory = language["inventory"](dict(text=value, protected=protected))
    writable = bytearray(len(value.encode()))
    for region in inventory["regions"]:
        for (start, end), fixed in zip(region["mapping"], region["immutable"]):
            if not fixed:
                writable[start:end] = b"\x01" * (end - start)
    # Blockquote lines also retain their exact wording, including unquoted Markdown.
    for quote in re.finditer(r"(?m)^[ \t]*>.*$", value):
        start, end = (len(value[:offset].encode()) for offset in quote.span())
        writable[start:end] = b"\x00" * (end - start)
    offsets = [0]
    for character in value:
        offsets.append(offsets[-1] + len(character.encode()))
    return [match for match in pattern.finditer(value) if all(writable[offsets[match.start()]:offsets[match.end()]])]


def _replace_matches(value, matches, render):
    parts, start = [], 0
    for match in matches:
        parts.extend((value[start:match.start()], render(match)))
        start = match.end()
    return "".join([*parts, value[start:]])


def _vocabulary_pattern(vocabulary):
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(key) for key in vocabulary) + r")(?!\w)")


def fixed_prose(value, vocabulary):
    if not vocabulary:
        return value
    matches = _editable_matches(value, _vocabulary_pattern(vocabulary))
    return _replace_matches(value, matches, lambda match: vocabulary[match[0]])


# The prose of a section without a view. Each other field holds a term, a quotation, a locator, a name, a value or a unit.
PROSE_FIELDS = {"comparison": "consequence", "claim": "answer"}


def replacement_map(section, locator):
    vocabulary = section.get("vocabulary", {})
    require(type(vocabulary) is dict, f"{locator}.vocabulary: expected replacement map")
    for previous, replacement in vocabulary.items():
        text(previous)
        text(replacement)
    return vocabulary


def replace_prose(kind, data, vocabulary):
    """Apply a replacement map to the prose of a section without a view. Return the data and the record of each word.

    A quotation inside the prose keeps its words. `kept` names each literal field that holds a word of the map.
    """
    applied, kept = [], []
    prose = PROSE_FIELDS.get(kind)
    if type(data) is not dict or prose == "answer" and data.get("kind") == "passage":
        prose = None

    if not vocabulary:
        return data, dict(applied=[], kept=[])
    pattern = _vocabulary_pattern(vocabulary)

    def literal(value, field):
        if isinstance(value, str):
            kept.extend(dict(field=field, word=match[0]) for match in pattern.finditer(value))
        elif isinstance(value, dict):
            for key, item in value.items():
                if field == "terms":
                    literal(key, field)
                literal(item, f"{field}.{key}" if field else str(key))
        elif isinstance(value, (list, tuple)):
            for number, item in enumerate(value):
                literal(item, f"{field}[{number}]")

    if prose and isinstance(data.get(prose), str):
        value = data[prose]
        matches = _editable_matches(value, pattern)
        positions = {match.start() for match in matches}
        applied = [dict(field=prose, **{"from": word, "to": vocabulary[word]})
                   for word in dict.fromkeys(match[0] for match in matches)]
        kept.extend(dict(field=prose, word=match[0]) for match in pattern.finditer(value)
                    if match.start() not in positions)
        literal({key: item for key, item in data.items() if key != prose}, "")
        data = dict(data, **{prose: _replace_matches(value, matches, lambda match: vocabulary[match[0]])})
    else:
        literal(data, "")
    return data, dict(applied=applied, kept=[row for number, row in enumerate(kept) if row not in kept[:number]])


IMAGE_SIGNATURES = (("png", b"\x89PNG\r\n\x1a\n", (".png",)), ("jpeg", b"\xff\xd8\xff", (".jpg", ".jpeg")))


def image_link(store, value):
    """Open one linked image of a section. The row states the format, the digest and the size of the file, or the reason of the failure."""
    row = dict(path=value.get("path") if type(value) is dict else None, state="failed", format=None, sha256=None, bytes=None)
    if type(value) is not dict or type(row["path"]) is not str or not value.keys() <= {"path", "sha256"}:
        return dict(row, reason="expected path and optional sha256")
    if store is None:
        return dict(row, reason="the report has no project to read the image from")
    try:
        raw = operations.project_file(store, row["path"]).read_bytes()
    except (OSError, RuntimeError, ValueError):
        return dict(row, reason="expected a readable direct project file")
    form, endings = next(((name, ends) for name, signature, ends in IMAGE_SIGNATURES if raw.startswith(signature)), (None, ()))
    row.update(format=form, sha256=digest(raw), bytes=len(raw))
    if form is None:
        return dict(row, reason="the file starts with no PNG or JPEG signature")
    if not row["path"].casefold().endswith(endings):
        return dict(row, reason=f"the file holds {form.upper()} data and its name has another ending")
    if value.get("sha256") not in (None, row["sha256"]):
        return dict(row, reason="the digest differs from sha256")
    return dict(row, state="verified", reason=f"the file starts with a {form.upper()} signature")


def protected_fields(view, data, requested):
    fields = {"material_uncertainty", "competing_evidence", "quotation"}
    if view == "result":
        if not requested or "quantity" in requested:
            fields.add("unit")
        if requested != {"quantity"} or data.get("material_uncertainty") or data.get("scope"):
            fields.update({"conditions", "scope"})
        if data.get("material_uncertainty") or at(data, "assessment.status") in {"PASS", "FAIL"}:
            fields.add("source")
    elif view == "inspection":
        fields.update({"scope", "source", "conditions", "observed", "expected"})
    elif view == "decision":
        fields.update({"scope", "source", "supporting_evidence", "owner", "model_interpretation",
                       "owner_decision", "authorized_changes", "competing_evidence"})
    elif view == "progress":
        fields.update({"receipt_id", "stage", "stage_state", "scope"})
    elif view == "diagnostic":
        fields.update({"affected_input", "failure_code", "recovery_reference", "scope"})
    return fields


def validate_typed_data(data, fields, locator):
    require(type(data) is dict, f"{locator}: expected structured data")
    for key, value in data.items():
        where = f"{locator}.{key}"
        if key in GROUPS:
            require(type(value) is dict and "status" in value, f"{where}: expected group with status")
            for leaf, item in value.items():
                name = f"{key}.{leaf}"
                require(name in fields, f"{locator}.{name}: unknown field")
                validate_field(fields[name], item, f"{locator}.{name}")
        else:
            require(key in fields, f"{where}: unknown field")
            validate_field(fields[key], value, where)


@functools.cache
def feature_tolerance_logic():
    path = operations.ROOT / "skills/feature-tolerances/scripts/assess.py"
    return runpy.run_path(str(path))


OWNER_APPROVAL_SOURCES = {"owner-decision", "owner-approved", "owner-approval"}
ASSESSMENT_SOURCES = {"engineering-assessment", "assessment", "inspection-report", "test-report",
                      "verification-report", "engineering-review", "check"}
TOLERANCE_SOURCES = {"standard", "code", "engineering-drawing", "drawing", "specification",
                     "engineering-specification", "manufacturer-specification", "datasheet",
                     "requirements", "requirement"}


def evidence_name(value):
    return re.sub(r"[\s_-]+", "-", value.strip().casefold()) if isinstance(value, str) else None


def interval_text(bounds, unit):
    parts = []
    for side in ("lower", "upper"):
        if side in bounds:
            inclusive = bounds[side]["inclusive"]
            mark = ("≥" if inclusive else ">") if side == "lower" else ("≤" if inclusive else "<")
            parts.append(f"{mark} {bounds[side]['value']}")
    return f"{' and '.join(parts)} {unit}"


def assessment_gap(data):
    assessment, tolerance = data.get("assessment", {}), data.get("tolerance", {})
    status = assessment.get("status", "UNKNOWN")
    if status not in {"PASS", "FAIL"}:
        return "Physical acceptability cannot be determined. The applicable feature tolerance or assessment evidence is missing."
    if tolerance.get("status") != "DEFINED" or tolerance.get("unit") != data.get("unit"):
        return "Physical acceptability cannot be determined. The feature tolerance or its units do not match."
    has_value = "value" in tolerance
    has_range = "range" in tolerance
    if has_value == has_range:
        return "Physical acceptability cannot be determined. The defined tolerance must contain one scalar value or one explicit range."
    if has_value and "relationship" not in data:
        return ("Physical acceptability cannot be determined. A scalar tolerance applies to a difference, and the "
                "measurement has no field relationship that states a difference.")
    if has_value and data["relationship"] != "differ by":
        return ("Physical acceptability cannot be determined. A scalar tolerance applies only to the "
                "symmetric difference; this measurement relationship requires an explicit range.")
    if not all(row.get("source") for row in (assessment, tolerance)):
        return "Physical acceptability cannot be determined. The assessment or tolerance lacks a pinned source."
    if data.get("competing_evidence"):
        return "Physical acceptability cannot be determined. The report retains competing evidence."
    source_roles = (
        (assessment, ASSESSMENT_SOURCES, {"physical-assessment", "owner-decision"}),
        (tolerance, TOLERANCE_SOURCES, {"tolerance", "source-claim", "owner-decision"}),
    )
    for record, allowed_sources, allowed_claims in source_roles:
        source = record["source"]
        kind = evidence_name(source["kind"])
        claim_type = evidence_name(source.get("claim_type"))
        if kind in OWNER_APPROVAL_SOURCES:
            if not (record.get("owner") or source.get("owner")):
                return "Physical acceptability cannot be determined. The owner authorization lacks an identified owner."
        elif kind not in allowed_sources:
            return "Physical acceptability cannot be determined. A source does not establish a physical assessment or applicable tolerance."
        if "claim_type" in source and claim_type not in allowed_claims:
            return "Physical acceptability cannot be determined. The source claim type does not establish a physical assessment or applicable tolerance."
    for key in APPLICABILITY_FIELDS:
        if key in data:
            if any(row.get(key) != data[key] for row in (assessment, tolerance)):
                differing = [name for name, row in (("assessment", assessment), ("tolerance", tolerance))
                             if row.get(key) != data[key]]
                return (f"Physical acceptability cannot be determined. {', '.join(differing)} "
                        f"differs from measurement in {key.replace('_', ' ')}.")
        elif assessment.get(key) != tolerance.get(key):
            differing = "assessment" if assessment.get(key) != tolerance.get(key) else "tolerance"
            return (f"Physical acceptability cannot be determined. The {differing} record "
                    f"differs from the other record in {key.replace('_', ' ')}.")
    if assessment.get("unit", data["unit"]) != data["unit"]:
        return "Physical acceptability cannot be determined. The assessment units or tolerance value are incompatible."
    if has_range:
        try:
            ends = feature_tolerance_logic()["interval"](tolerance["range"])
            observed = feature_tolerance_logic()["in_interval"](Decimal(str(data["quantity"])), ends)
        except (ValueError, KeyError, TypeError):
            return "Physical acceptability cannot be determined. The explicit feature tolerance range is invalid."
    else:
        if tolerance["value"] < 0:
            return "Physical acceptability cannot be determined. The assessment units or tolerance value are incompatible."
        observed = abs(data["quantity"]) <= tolerance["value"]
    if (status == "PASS") != observed:
        return "Physical acceptability cannot be determined. The reported assessment conflicts with the measured difference and applicable tolerance."
    return None


def measurement_markdown(data, visible, requested, vocabulary):
    tolerance = data.get("tolerance", {})
    if tolerance.get("status") == "DEFINED":
        require("unit" in tolerance and ("value" in tolerance) != ("range" in tolerance),
                "measurement.tolerance: defined tolerance requires a unit and one scalar value or explicit range")
    quantity = quantity_text(data, key="quantity", skip=tuple(QUALIFIERS)) if "quantity" in data else "(no value stated)"
    if requested == {"quantity"} and not any(key in visible for key in ("scope", "conditions", "material_uncertainty", "competing_evidence", "quotation")):
        return quantity, None
    physical = any(key.startswith("assessment.") or key == "assessment" for key in requested)
    assessment_requested = physical or at(data, "assessment.status") in {"PASS", "FAIL"}
    gap = assessment_gap(data) if assessment_requested else None
    blocks = []
    if physical:
        blocks.append(gap or f"Physical assessment {data['assessment']['status']}. "
                      + fixed_prose(data["assessment"].get("finding", ""), vocabulary))
        if gap:
            if "assessment.status" in requested and "assessment.status" in visible:
                blocks.append("Supplied assessment status — " + visible["assessment.status"])
            if "assessment.finding" in requested and "assessment.finding" in visible:
                blocks.append("Supplied assessment finding — " + fixed_prose(visible["assessment.finding"], vocabulary))
    if "quantity" in visible or physical:
        subject = fixed_prose(data.get("object", "(no object stated)"), vocabulary)
        relation = data.get("relationship", "is")
        context = f" ({context_label(data['conditions'])})" if "conditions" in visible else ""
        blocks.append(f"{subject} {relation} {quantity}{context}." if "object" in visible or physical or "object" not in data else quantity)
    if assessment_requested and not gap:
        if not physical:
            blocks.append(f"Physical assessment {data['assessment']['status']}. "
                          + fixed_prose(data["assessment"].get("finding", ""), vocabulary))
        blocks.append("Assessment evidence — " + source_label(data["assessment"]["source"]))
        blocks.append("Tolerance evidence — " + source_label(tolerance["source"]))
        if physical and not ("tolerance.value" in visible or "tolerance.range" in visible):
            if "range" in tolerance:
                blocks.append(f"Applicable tolerance — {interval_text(tolerance['range'], tolerance['unit'])}")
            else:
                blocks.append(f"Applicable tolerance — {tolerance['value']} {tolerance['unit']}")
    elif gap and not physical:
        blocks.append(gap)
    elif not physical:
        fields = [key for key in ("assessment.status", "assessment.finding", "assessment.source") if key in visible]
        if fields:
            blocks.append("Assessment — " + "; ".join(
                source_label(visible[key]) if key.endswith(".source") else fixed_prose(visible[key], vocabulary)
                for key in fields
            ))
    tolerance_fields = [key for key in ("tolerance.status", "tolerance.value", "tolerance.range", "tolerance.unit", "tolerance.source")
                        if key in visible]
    if tolerance_fields:
        value = f"{tolerance['value']} {tolerance['unit']}" if "tolerance.value" in visible else ""
        if "tolerance.range" in visible:
            value = interval_text(tolerance["range"], tolerance["unit"])
        if "tolerance.unit" in visible and "tolerance.value" not in visible and "tolerance.range" not in visible:
            value = tolerance["unit"]
        fields = ([tolerance["status"]] if "tolerance.status" in visible else []) + ([value] if value else [])
        if "tolerance.source" in visible:
            fields.append(source_label(tolerance["source"]))
        if fields:
            blocks.append("Tolerance — " + " · ".join(fields))
    already_rendered = {"assessment.status", "assessment.finding", "assessment.source",
                        "tolerance.status", "tolerance.value", "tolerance.range", "tolerance.unit", "tolerance.source"}
    for key, value in visible.items():
        group, _, leaf = key.partition(".")
        if group in GROUPS and key not in already_rendered:
            blocks.append(f"{group.capitalize()} {leaf.replace('_', ' ')} — {context_label(value)}")
    if physical and "assessment.source" in requested and "assessment.source" in visible and gap:
        blocks.append("Supplied assessment source — " + source_label(visible["assessment.source"]))
    for key in ("scope", "source", "material_uncertainty", "quotation", "competing_evidence"):
        if key in visible:
            blocks.append(render_field(key, visible[key], vocabulary))
    if not physical:
        rendered_by_measurement = {"object", "unit", "conditions"} if "quantity" in visible else set()
        for key in dict.fromkeys(("object", "unit", "relationship", "claim_type", *APPLICABILITY_FIELDS)):
            if key != "scope" and key in requested and key in visible and key not in rendered_by_measurement:
                blocks.append(render_field(key, visible[key], vocabulary))
    return "\n\n".join(filter(None, blocks)), gap


def render_field(key, value, vocabulary):
    label = key.replace("_", " ").capitalize()
    if key == "quotation":
        return "> " + value
    if key in {"source", "recovery_reference"}:
        return f"{label} — {source_label(value)}"
    if key in {"supporting_evidence", "competing_evidence"}:
        return f"{label} — " + "; ".join(source_label(item) for item in value)
    if key in {"observed", "expected"}:
        return f"{label} — {quantity_text(value)}" + (f" ({source_label(value['source'])})" if value.get("source") else "")
    if key == "alternatives":
        blocks = ["The record lists these alternatives:", ""]
        for option in value:
            blocks.append(f"- {option['id']}" + (f" — {fixed_prose(option['description'], vocabulary)}"
                          if option.get("description") else ""))
            for name in ("supporting_evidence", "competing_evidence"):
                if option.get(name):
                    blocks.append("  " + render_field(name, option[name], vocabulary))
        return "\n".join(blocks)
    if type(value) is list:
        value = ", ".join(value)
    if type(value) is dict:
        value = context_label(value)
    if key in {"finding", "model_interpretation", "next_intervention"}:
        value = fixed_prose(value, vocabulary)
    return f"{label} — {value}"


REQUIRED_VIEW_FIELDS = {
    "result": ("object", "quantity", "unit", "source"),
    "progress": ("receipt_id", "stage", "stage_state"),
    "decision": ("alternatives",),
    "inspection": ("observed", "expected", "scope"),
    "diagnostic": ("affected_input", "failure_code", "recovery_reference"),
}


def _listed(names):
    """Field names as one phrase: a, b or c."""
    words = [name.replace("_", " ") for name in names]
    return " or ".join(filter(None, (", ".join(words[:-1]), words[-1])))


def render_typed(view, data, fields, layers, requested, vocabulary, locator):
    validate_typed_data(data, fields, locator)
    protected = protected_fields(view, data, requested)
    if "tolerance.value" in requested or "tolerance.range" in requested:
        protected.add("tolerance.unit")
    selected = set(requested)
    selected.update(key for key in fields if key.partition(".")[0] in requested & GROUPS)
    hidden = set()
    if view == "result":
        for group, state in (("assessment", "OPEN"), ("tolerance", "UNDEFINED")):
            if at(data, f"{group}.status") == state:
                hidden.update(key for key in fields if key.startswith(f"{group}."))
    visible = project_fields(data, fields, layers, selected, protected, hidden=hidden)
    if view == "decision" and "alternatives" in data and "alternatives" not in visible:
        evidence_options = [
            {"id": option["id"], **{name: option[name] for name in ("supporting_evidence", "competing_evidence")
                                    if option.get(name)}}
            for option in data["alternatives"]
            if option.get("supporting_evidence") or option.get("competing_evidence")
        ]
        if evidence_options:
            visible["alternatives"] = evidence_options
    if view == "result":
        rendered, gap = measurement_markdown(data, visible, requested, vocabulary)
    else:
        if view == "inspection" and {"observed", "expected"} <= data.keys():
            left, right = data["observed"], data["expected"]
            compatible = all(left.get(key) == right.get(key) for key in ("unit", "scope", "conditions"))
            if not compatible:
                differing = [key for key in ("unit", "scope", "conditions")
                             if left.get(key) != right.get(key)]
                mismatch = "Observed and expected facts use different units, scope or conditions: " + "; ".join(
                    f"{key}: observed {left.get(key, 'MISSING')!r}, expected {right.get(key, 'MISSING')!r}"
                    for key in differing
                ) + "."
                visible.pop("finding", None)
            else:
                mismatch = None
        else:
            mismatch = None
        rendered = "\n\n".join(render_field(key, item, vocabulary) for key, item in visible.items())
        if mismatch:
            rendered = "\n\n".join(filter(None, (rendered, mismatch)))
        gap = None
    # TODO: the code after this check must handle the missing value
    check_warning(rendered or not requested, f"{locator}: requested fields do not have a supplied value")
    absent = [field for field in REQUIRED_VIEW_FIELDS[view] if field not in data]
    absent += [f"{side} {field}" for side in ("observed", "expected") if view == "inspection" and side in data
               for field in ("unit", "source") if data[side].get(field) is None]
    if absent:
        rendered = "\n\n".join(filter(None, (rendered, f"The record states no {_listed(absent)}.")))
    return dict(markdown=rendered, record=data, visible_fields=visible, assessment_gap=gap,
                **(dict(absent=absent) if absent else {}), **(dict(complete=False) if absent or gap else {}))


def lookup_gap(section, store, state):
    lookup = section.get("required_lookup")
    if lookup is None:
        return
    require(type(lookup) is dict and "source" in lookup and lookup.keys() <= {"source", "evidence"},
            "required_lookup: expected source and optional supplied evidence")
    source = lookup["source"]
    if isinstance(source, dict):
        source_pointer(source, "required_lookup.source")
        label = source_label(source)
    else:
        label = text(source)
    evidence = lookup.get("evidence")
    if evidence is not None:
        source_pointer(evidence, "required_lookup.evidence")
        matches = (all(evidence.get(key) == source.get(key) for key in ("kind", "id", "revision", "digest", "locator")
                       if key in source) if isinstance(source, dict) else evidence["id"] == source)
        require(matches, f"required source {label}: supplied evidence identity differs")
        return
    if store is not None:
        try:
            operations.components.require_skills(store, state, operations.components.KNOWLEDGE_SEARCH)
        except ValueError as error:
            raise ValueError(f"required source {label}: {error}; the section supplies no evidence from this source") from error
    raise ValueError(f"required source {label}: the section supplies no evidence from this source")


def _recommended_option(row):
    """The recorded alternative that the recommendation of an occurrence names, or an empty record."""
    suggestion = row.get("recommendation")
    name = suggestion.get("alternative") if isinstance(suggestion, dict) else suggestion
    options = row.get("alternatives")
    return next((option for option in options if isinstance(option, dict) and name and option.get("name") == name),
                {}) if isinstance(options, list) else {}


OCCURRENCE_REQUIRED = ("id", "subject", "function", "scope", "scope_role", "verdict", "evidence_status", "action",
                       "identity", "conditions")
OPEN_VERDICTS = {
    "UNKNOWN": "A fact that this check needs is missing, so the check gives no result.",
    "OPEN": "This item has no result.",
    "CONFLICT": "Facts, sources or results for this item disagree.",
    "INCONCLUSIVE": "The check ran with all facts, and they do not decide the result.",
    "UNDETERMINED": "The check of this item has not run.",
}


def _occurrence(index, record):
    """Read one record. Return the row, its gaps and the text of each absent input. A wrong value raises its field."""
    where = f"delivery[{index}]"
    require(type(record) is dict and record, f"{where}: expected a record with fields")
    for field in OCCURRENCE_REQUIRED:
        require(record.get(field) is None or printable(record[field]) and record[field].strip(),
                f"{where}.{field}: expected text without a line break")
    absent = [field for field in OCCURRENCE_REQUIRED if record.get(field) is None]
    notes = [f"The record states no {_listed(absent)}."] if absent else []
    row = dict(record, id=record.get("id") or where)
    supplied = [] if record.get("evidence") is None else record["evidence"]
    require(type(supplied) is list, f"{where}.evidence: expected a list")
    row["evidence"], partial = [], []
    for position, item in enumerate(supplied):
        place = f"{where}.evidence[{position}]"
        require(type(item) is dict, f"{place}: expected a record with source, locator and claim")
        for key in ("source", "locator", "claim"):
            require(item.get(key) is None or printable(item[key]) and item[key].strip(),
                    f"{place}.{key}: expected text without a line break")
        lacks = [key for key in ("source", "locator", "claim") if item.get(key) is None]
        if lacks:
            held = "; ".join(f"{key} {public_value(item[key])}" for key in ("source", "locator", "claim") if key not in lacks)
            partial.append(item)
            notes.append(f"One evidence item states no {_listed(lacks)}" + (f" ({held})." if held else "."))
        else:
            row["evidence"].append(item)
    if partial:
        row["incomplete_evidence"] = partial
    if not supplied and record.get("scope_role") == "target":
        notes.append("The record names no source for this item.")
    missing = record.get("missing_facts") or []
    require(type(missing) is list, f"{where}.missing_facts: expected a list")
    gaps = []
    for position, item in enumerate(missing):
        require(type(item) is dict and all(item.get(key) is None or printable(item[key]) and item[key].strip()
                                           for key in ("fact", "decision", "impact")),
                f"{where}.missing_facts[{position}]: expected the texts fact, decision and impact")
        lacks = [key for key in ("fact", "decision", "impact") if item.get(key) is None]
        if lacks:
            notes.append(f"One missing fact of the record states no {_listed(lacks)}.")
        gaps.append(dict(item, occurrence=row["id"]))
    if record.get("conflict"):
        require(printable(record["conflict"]), f"{where}.conflict: expected text")
    return row, gaps, notes


def grouped_delivery(records):
    """Group supplied occurrence records and derive eligible correction proposals. One refused record leaves the others."""
    require(type(records) is list, "delivery: expected a list of occurrence records")
    from .decisions import advice_allowed

    occurrences = []
    gaps = []
    conflicts = []
    refused = []
    open_items = []
    by_id = {}
    grouped = {}
    for index, record in enumerate(records):
        try:
            row, found, notes = _occurrence(index, record)
            require(row["id"] not in by_id, f"delivery[{index}].id: duplicate occurrence identifier")
        except ValueError as error:
            named = record.get("id") if type(record) is dict else None
            named = named if printable(named) and named.strip() else None
            refused.append(dict(index=index, id=named, reason=(f"record {named}: " if named else "") + str(error)))
            continue
        occurrences.append(row)
        by_id[row["id"]] = row
        gaps += found
        if row.get("conflict"):
            conflicts.append(dict(id=row["id"], detail=row["conflict"]))
        if row.get("scope_role") in (None, "target"):
            status, verdict = row.get("evidence_status"), row.get("verdict")
            if verdict in OPEN_VERDICTS and not (found or row.get("conflict")):
                notes.append(OPEN_VERDICTS[verdict])
            if status not in (None, "complete") and not found:
                notes.append("The evidence for this item is incomplete." if status == "incomplete" else
                             f"The record states the evidence for this item as “{status}”.")
            if notes or verdict in OPEN_VERDICTS or status != "complete":
                open_items.append(dict(id=row["id"], verdict=verdict, evidence_status=status, notes=notes))
        elif notes:
            open_items.append(dict(id=row["id"], verdict=row.get("verdict"), evidence_status=row.get("evidence_status"), notes=notes))
        key = digest({field: value for field, value in record.items() if field != "id"})
        grouped.setdefault(key, []).append(row["id"])
    shared = [dict(occurrences=ids, record=by_id[ids[0]])
              for ids in grouped.values() if len(ids) > 1]
    proposals = []
    for ids in grouped.values():
        row = by_id[ids[0]]
        if row.get("verdict") != "FAIL" or not advice_allowed(row):
            continue
        if row.get("conflict") or row.get("missing_facts"):
            continue
        if any(item.get("reference_issue") for item in row["evidence"]):
            gaps.append(dict(occurrence=", ".join(ids), fact="matching source and reference conditions",
                             decision="corrective proposal", impact="The evidence uses a different reference."))
            continue
        if row.get("evidence_status") != "complete" or not row["evidence"]:
            gaps.append(dict(occurrence=", ".join(ids), fact="evidence for " + (row.get("function") or _name(row)),
                             decision="corrective proposal", impact="The record lacks a complete evidence basis."))
            continue
        required = ("requirement", "deviation", "consequence", "method", "interfaces", "check")
        missing = [key for key in required if not row.get(key)]
        if missing:
            gaps.append(dict(occurrence=", ".join(ids), fact=", ".join(missing),
                             decision="corrective proposal", impact="the supported defect lacks a complete correction basis"))
            continue
        proposal = dict(occurrences=ids, **{key: row[key] for key in required}, evidence=row["evidence"])
        for optional in ("alternatives", "recommendation", "conflict_policy", "recovery",
                         "scope_source", "region", "permitted_operations", "rationale", "technique", "retain"):
            if row.get(optional):
                proposal[optional] = row[optional]
        proposals.append(proposal)
        if _recommended_option(row).get("feasible") is False:
            gaps.append(dict(occurrence=", ".join(ids), fact="a decision on the recommended option",
                             decision="recommendation", impact=f"The record recommends {_recommended_option(row)['name']} "
                                                               "and states that it is not feasible."))
    return dict(occurrences=occurrences, groups=shared, proposals=proposals, gaps=gaps, conflicts=conflicts,
                open_items=open_items, refused=refused)


def _name(row):
    """The subject of an occurrence, or its identifier when the record states no subject."""
    return row.get("subject") or f"Item {row['id']}"


def _sentences(*values):
    """Preserve each supplied clause once, without paraphrasing quantities or claims."""
    parts = []
    for value in values:
        if isinstance(value, list):
            value = _sentences(*value)
        if not isinstance(value, str) or not value.strip():
            continue
        value = value.strip()
        if not value.endswith((".", "!", "?", "。", ".”", "!”", "?”")):
            value += "."
        if value not in parts:
            parts.append(value)
    return " ".join(parts)


def _gap_impact(row, gap):
    """Explain a numeric point estimate without treating it as the final verdict."""
    impact = gap.get("impact")
    if impact and impact.startswith("Point assessment ") and row.get("point_verdict") in {"PASS", "FAIL"}:
        relation = "meets" if row["point_verdict"] == "PASS" else "violates"
        return f"The point estimate {relation} the limit. The uncertainty interval crosses it."
    return impact


def _overview(rows, *, details_follow=False):
    """Use a consequential finding as the lead when the caller provides no summary."""
    if not rows:
        return "The investigation supplied no findings."
    failed = [row for row in rows if row.get("verdict") == "FAIL"]
    open_items = [row for row in rows if row.get("conflict") or row.get("missing_facts")]
    if details_follow and len(failed) > 1:
        # Without a supplied conclusion, summarize the reviewed groups. The
        # first local failure alone cannot answer the project-level question.
        pending = sum(row.get("verdict") not in ("PASS", "FAIL") for row in rows)
        result = f"The review found defects in {len(failed)} of {len(rows)} findings."
        if pending:
            result += f" The evidence leaves {pending} further " + ("question" if pending == 1 else "questions") + " open."
        return result
    if details_follow and failed:
        row = failed[0]
        effect = row.get("consequence") or row.get("deviation") or row.get("observation")
        if effect:
            return _sentences(f"**{_name(row)}.** {effect}")
    lines = []
    if failed:
        lines.append("The checks found defects in " +
                     ", ".join(dict.fromkeys(_name(row) for row in failed)))
    for row in (failed or open_items or rows):
        effect = row.get("consequence") or row.get("deviation") or row.get("observation")
        if row.get("conflict"):
            effect = _sentences(effect, row["conflict"])
        elif row.get("missing_facts"):
            effect = _sentences(effect, *[_gap_impact(row, gap) for gap in row["missing_facts"]])
        elif row.get("verdict") == "PASS" and not effect:
            effect = row.get("action") if row.get("action") != "retain" else "Keep the current arrangement"
        if effect:
            lines.append(f"**{_name(row)}.** {_sentences(effect)}")
    if lines:
        return "\n\n".join(_sentences(line) for line in lines)
    return "The investigation supplies no conclusion for this scope."


def _scope_restriction(row):
    from .decisions import _valid_scope, advice_allowed
    if ("permitted_operations" not in row and "scope_source" not in row) or advice_allowed(row):
        return None
    if not _valid_scope(row):
        return "The record names no applicable region and source of permission for a recommendation."
    if "analyze" not in row["permitted_operations"]:
        return "The request excludes analysis of this interface."
    return "The request excludes recommendations for this interface."


def _source_work(item):
    """Separate conflicting pins. Different locations in one work share one entry."""
    return tuple(str(item.get(k, "")) for k in ("source", "title", "author", "issuer", "edition",
                                                 "revision", "digest", "sha256", "date", "link"))


def _source_index(rows):
    works = {}
    for row in rows:
        refs = list(row["evidence"])
        scope = row.get("scope_source")
        if isinstance(scope, dict) and isinstance(scope.get("locator"), str) and scope["locator"].strip():
            refs.append(dict(scope, source=scope.get("id") or "Scope instruction"))
        for item in refs:
            work = works.setdefault(_source_work(item), dict(item=item, uses={}, index=len(works) + 1))
            work["uses"].setdefault(item["locator"], {})[_name(row)] = None
    for work in works.values():
        work["locations"] = {key: i for i, key in enumerate(work["uses"], 1)}
    return works


def _citation(item, works, markdown_only=False):
    work = works[_source_work(item)]
    index = work["index"]
    locator = work["locations"][item["locator"]]
    target = "sources" if markdown_only else f"source-{index}-{locator}"
    title = item.get("title") or item["source"]
    if item.get("use") == "method_only":
        title = f"Method precedent from {title}"
    return f"[{title} · {index}.{locator}](#{target})"


def _repeated_works(items):
    """{number of an entry: (number of an earlier entry with the same original, uncertain)}."""
    records, titles = [], {}
    for item in items:
        titles.setdefault(str(item.get("source")), set()).add(lineage.title_key(item.get("title")) or None)
    for item in items:
        source, record = item.get("source"), {key: value for key, value in item.items() if key not in ("id", "kb", "kind")}
        if isinstance(source, str) and source.count(":") >= 2:
            record.update(zip(("kb", "kind", "id"), source.split(":", 2)))
        elif len(titles[str(source)] - {None}) < 2:  # one name for works with different titles identifies no work
            record["id"] = source
        records.append(record)
    result = {}
    for group in lineage.originals(records):
        first, *others = group["members"]
        for other in others:
            pair = lineage.originals([records[first], records[other]])
            result[other + 1] = first + 1, group["uncertain"] and (len(pair) > 1 or pair[0]["uncertain"])
    return result


def _bibliography(rows, supplements, markdown_only=False):
    works = _source_index(rows)
    # Projects can supply sources that only a figure, assumption or calculation uses.
    notes = []
    require(type(supplements) is list, "sources: expected a list of permitted references")
    for item in supplements:
        if isinstance(item, str):
            notes.append(text(item))
        elif isinstance(item, dict) and item.get("permitted") is not False:
            work = works.setdefault(_source_work(item), dict(item=item, uses={}))
            use = item.get("use") or "The reference lacks its use."
            work["uses"].setdefault(item.get("locator") or "Locator missing", {})[use] = None
    lines = ["## Sources"]
    repeated = _repeated_works([work["item"] for work in works.values()])
    for index, work in enumerate(works.values(), 1):
        item = work["item"]
        title = item.get("title") or item.get("source") or "Untitled work"
        link = item.get("link")
        if isinstance(link, str) and re.fullmatch(r"(?:https?://|[A-Za-z0-9._-]+/)[^\s()<>\\]+", link):
            title = f"[{title}]({link})"
        details = [item.get("author") or item.get("issuer"), title, item.get("edition"),
                   item.get("date"), item.get("source") if item.get("title") else None]
        if item.get("revision") is not None:
            details.append(f"revision {item['revision']}")
        fingerprint = item.get("digest") or item.get("sha256")
        if fingerprint:
            details.append(f"SHA-256 `{fingerprint}`")
        description = ", ".join(str(value) for value in details if value)
        missing = []
        if not fingerprint and item.get("revision") is None and not item.get("edition"):
            missing.append("edition or revision")
        if not item.get("author") and not item.get("issuer"):
            missing.append("author or issuing body")
        if not item.get("date"):
            missing.append("date")
        if missing:
            description += ". The record lacks " + ", ".join(missing)
        if index in repeated:
            first, uncertain = repeated[index]
            description += f". {'Possibly the same' if uncertain else 'Same'} original as source {first}"
        anchor = "" if markdown_only else f'<a id="source-{index}"></a>\n\n'
        lines.append(f"{anchor}**{index}.** {_sentences(description)}")
        locations = []
        for i, (locator, uses) in enumerate(work["uses"].items(), 1):
            anchor = "" if markdown_only else f'<a id="source-{index}-{i}"></a>'
            locations.append(f"- {anchor}{index}.{i} {locator} — " + ", ".join(uses))
        lines.append("\n".join(locations))
    lines.extend(dict.fromkeys(notes))
    if len(lines) == 1:
        lines.append("The investigation supplied no source references.")
    return "\n\n".join(lines)


def _statement_details(item, row):
    """The original wording of a statement, and the scope and conditions that differ from the finding."""
    details, quotation = [], item.get("quotation")
    if isinstance(quotation, str) and quotation.strip() and quotation.strip() != item["claim"].strip():
        details.append(f"Original wording: “{quotation.strip()}”")
    applicability = item.get("applicability")
    for key, label in (("scope", "Scope"), ("conditions", "Conditions")):
        value = applicability.get(key) if isinstance(applicability, dict) else None
        if isinstance(value, dict):
            value = "; ".join(f"{name}: {part}" for name, part in value.items())
        if (isinstance(value, str) and value.strip()
                and " ".join(value.casefold().split()) != " ".join(str(row.get(key, "")).casefold().split())):
            details.append(f"{label} of this statement: {value.strip()}")
    if isinstance(item.get("datum"), str) and item["datum"].strip():
        details.append(f"Datum of this statement: {item['datum'].strip()}")
    return details


def _claim(item, row):
    # A source passage, a calculation and an inference have different authors.
    origin, use = item.get("origin"), item.get("use")
    kind = lineage.kind(origin or use)
    source = item.get("title") or item["source"]
    if kind == "source" and not origin:
        label = f"Claim from {source}"
    elif kind:
        label = lineage.KINDS[kind]
    elif (origin or use) == "method_only":
        label = "Method only"
    else:
        label = f"Unclassified ({origin})" if origin else "Origin not stated"
    if use == "method_only" and (origin or use) != "method_only":
        label += " for method only"
    claim = f"“{item['claim']}”" if kind == "quotation" else item["claim"]
    return _sentences(f"**{label}.** {claim}", *_statement_details(item, row), item.get("warning"), item.get("reference_issue"),
                      item.get("reason"), item.get("derivation"), item.get("assumptions"),
                      item.get("limits"), item.get("applicability_note"))


def _figure(name, images):
    return name if figure_issue(name, images) is None else None


def figure_issue(name, images):
    """The reason why the report shows no image of this name, or None."""
    if not isinstance(name, str) or not name.strip():
        return "the record states no file name"
    if not re.fullmatch(r"[a-zA-Z0-9_-]+[.](?:png|jpg|jpeg)", name, re.I | re.A):
        return (f"the file name {public_value(name)} is outside the accepted form (letters, digits, _ and -, "
                "the extension .png, .jpg or .jpeg, and no folder)")
    held = images.get(name) if isinstance(images, dict) else None
    if held is None:
        return "the survey holds no SHA-256 digest for its file"
    return None if isinstance(held, str) and re.fullmatch("[0-9a-f]{64}", held) else "the survey holds a malformed SHA-256 digest for its file"


def _illustrations(row):
    """Read legacy image names or an ordered list of separately captioned views."""
    value = row.get("figure")
    if isinstance(value, str):
        yield value, _name(row)
    elif isinstance(value, list):
        for entry in value:
            yield (entry.get("name"), entry.get("caption")) if isinstance(entry, dict) else (None, None)


def _reader_details(row, errors):
    """Keep the original record. Isolate a malformed translation or correction sequence."""
    for field, required, optional in (("terms", ("original", "translation", "source"), "transliteration"),
                                      ("correction_steps", ("operation", "reason"), "check")):
        if field not in row:
            continue
        items = row[field]
        if isinstance(items, list) and all(
            isinstance(item, dict) and all(isinstance(item.get(k), str) and item[k].strip()
                                           and item[k].isprintable() for k in (*required, optional)
                                           if k != optional or k in item)
            for item in items
        ):
            continue
        errors.append(dict(section=row["id"], kind=field,
                           reason=f"{_name(row)} needs {', '.join(required)} in each {field} entry."))
        del row[field]


def delivery_markdown(delivery, *, writer=None, cache=None, terminology=None,
                      intention=None, survey=None, requested=(), presentation=None, subject=None, conclusion=None,
                      images_hidden=False):
    """Identify the subject and question before presenting the result and supporting evidence."""
    from .decisions import advice_allowed
    from .drafting import draft_sections

    memberships = {key: group["occurrences"] for group in delivery["groups"] for key in group["occurrences"]}
    rows = [row for row in delivery["selected_occurrences"]
            if row["id"] == memberships.get(row["id"], [row["id"]])[0]]
    prose, receipt = draft_sections(rows, writer=writer, cache=cache, terminology=terminology)
    proposals = {row["occurrences"][0] for row in delivery["proposals"]}
    survey = survey or {}
    images = survey.get("images", {})
    shown = set()
    refused = []

    def not_shown(name, caption, occurrence=None):
        """Name an illustration that the report cannot show. A visibility rule that hides the images hides this line too."""
        caption = caption if isinstance(caption, str) and caption.strip() else None
        reason = figure_issue(name, images) or (None if caption else "the record states no caption")
        if images_hidden or not reason:
            return bool(reason)
        refused.append(dict(section="figure", kind="figure", occurrence=occurrence, name=name, reason=reason))
        blocks.append(f"Figure not shown — {caption or 'no caption stated'}: {reason}.")
        return True

    works = _source_index(rows)
    anchors = {row["id"]: f"finding-{i}" for i, row in enumerate(rows, 1)}
    presentation = presentation or {}
    plain = presentation.get("markdown_only") is True
    shared_scope = rows and all(row.get("scope") == rows[0].get("scope") for row in rows)
    heading = subject or (_name(rows[0]) if len(rows) == 1 else rows[0].get("scope") if shared_scope else None)
    if not heading and rows:
        heading = " · ".join(dict.fromkeys(_name(row) for row in rows))
    blocks = [f"## {text(heading)}" if heading else "## Findings", _sentences(intention)]
    tabular = presentation.get("result_table") is True
    blocks.append(_sentences(conclusion) or _overview(rows, details_follow=tabular))
    if tabular:
        summary = []
        for row in rows:
            if row.get("verdict") in ("PASS", "NOT_APPLICABLE") and not row.get("missing_facts") and not row.get("conflict"):
                continue
            effect = row.get("consequence") or row.get("deviation") or row.get("observation")
            if not isinstance(effect, str) or not effect.strip():
                effect = row.get("conflict") or _sentences(*[
                    _gap_impact(row, gap) for gap in row.get("missing_facts", [])])
                if not effect:
                    effect = _sentences("The investigation lacks a result for “" + (row.get("function") or _name(row)) + "”")
            if row["id"] in proposals:
                next_step = row["method"] if row.get("action") in {None, "resolve", "retain"} else row["action"]
            else:
                next_step = _scope_restriction(row) or row.get("check")
            if not isinstance(next_step, str) or not next_step.strip():
                next_step = row.get("recovery") or "See the evidence gap below."
            name = _name(row) if plain else f"[{_name(row)}](#{anchors[row['id']]})"
            summary.append((name, effect, next_step))
        if summary:
            blocks.append(table(["Subject", "Effect", "Proposed action or check"], summary))
    overview = _figure(presentation.get("overview_image"), images)
    if overview and presentation.get("overview_caption"):
        blocks.append(f"![{text(presentation['overview_caption'])}]({overview})")
        shown.add(overview)
    elif presentation.get("overview_image"):
        not_shown(presentation["overview_image"], presentation.get("overview_caption"))
    common = {key: rows[0][key] for key in ("scope", "conditions") if rows and rows[0].get(key)
              and all(r.get(key) == rows[0][key] for r in rows)}
    if common:
        blocks.append(" · ".join(common.values()))
    shared_method = (presentation.get("shared_method") is True and len(rows) > 1
                     and all(row.get(field) == rows[0].get(field) for row in rows[1:]
                             for field in ("scope", "region", "conditions", "function", "requirement",
                                           "scope_role", "scope_source", "permitted_operations", "check")))
    if shared_method:
        first = rows[0]
        shared_position = len(blocks)
        blocks.append("**Method for all listed observations.** " +
                      _sentences(first["function"], first.get("requirement"), first.get("check")))
    if survey.get("assumptions"):
        blocks.append("**Assumptions.** " + _sentences(survey["assumptions"]))
    rules = [item.get("selection_policy") for item in rows if item["id"] in proposals]
    shared_policy = (rules[0] if len(rules) > 1 and isinstance(rules[0], str)
                     and all(rule == rules[0] for rule in rules) else None)
    if shared_policy:
        blocks.append("**Selection rule for all proposed corrections.** " + _sentences(shared_policy))
    for row in rows:
        key = row["id"]
        ids = memberships.get(key, [key])
        label = ", ".join(ids)
        title = _name(row)
        if len(ids) > 1 or "id" in requested:
            title += f" ({label})"
        allowed = advice_allowed(row)
        explicit_scope = "permitted_operations" in row or "scope_source" in row
        if not plain:
            blocks.append(f'<a id="{anchors[key]}"></a>')
        blocks.append(f"### {title}")
        if not shared_method:
            blocks.append(_sentences(row.get("function"), row.get("requirement")))
        explanation = (prose[key] if key in prose and key not in receipt["fallback"]
                       else _sentences(row.get("reason"), row.get("consequence")))
        observation = row.get("deviation") or row.get("observation")
        blocks.append(_sentences(None if key in receipt["composed"] else observation,
                                 row.get("uncertainty"), explanation))
        for term in row.get("terms", []):
            parts = [text(term["original"])]
            if term.get("transliteration"):
                parts.append(text(term["transliteration"]))
            parts.append(text(term["translation"]))
            blocks.append(" · ".join(parts) + " — " + text(term["source"]))

        flagged = _limit_flags(row)
        blocks.append(flagged)
        for item in delivery["open_items"]:
            if item["id"] == key:
                # The three flags of a limit check already name its open points.
                blocks.append(_sentences(*(note for note in item["notes"] if not flagged or note not in OPEN_VERDICTS.values())))
        if row.get("conflict"):
            conflict_subject = label if "id" in requested else _name(row)
            blocks.append(f"**Conflict for {conflict_subject}** — {row['conflict']}")
        if explicit_scope and (not shared_method or row is rows[0]):
            scope = row.get("scope_source")
            citation = ""
            if isinstance(scope, dict) and isinstance(scope.get("locator"), str) and scope["locator"].strip():
                citation = _citation(dict(scope, source=scope.get("id") or "Scope instruction"), works, plain)
            restriction = _sentences(row.get("region"), _scope_restriction(row), citation)
            if shared_method:
                blocks.insert(shared_position, restriction)
            else:
                blocks.append(restriction)
        elif not explicit_scope and row.get("scope_role") != "target":
            blocks.append({"excluded": "The request excludes this item.",
                           "deferred": "The request defers this item.",
                           "control": "Outside correction scope.",
                           "boundary": "The request identifies this interface as a boundary.",
                           "reference": "This item supplies reference evidence."}.get(row.get("scope_role")))
        local = [row[k] for k in ("scope", "conditions") if k not in common and row.get(k)]
        if local:
            blocks.append(" · ".join(local))
        for item in row["evidence"]:
            duplicate = item["claim"] in (observation, row.get("function"), row.get("requirement"),
                                          row.get("consequence"), row.get("method") if allowed else None)
            citation = _citation(item, works, plain)
            qualifiers = ("use", "origin", "reference_issue", "warning", "reason", "limits",
                          "applicability_note", "derivation", "assumptions")
            if duplicate and not any(item.get(k) for k in qualifiers) and not _statement_details(item, row):
                blocks.append(citation)
            else:
                blocks.append(f"{_claim(item, row)} {citation}")
        for filename, caption in _illustrations(row):
            if not_shown(filename, caption, key):
                continue
            name = filename
            caption = caption.replace("[", r"\[").replace("]", r"\]")
            if name not in shown:
                blocks.append(f"![{caption}]({name})")
                shown.add(name)
                if isinstance(row["figure"], list):
                    blocks.append(f"[{caption}]({name})")
            else:
                blocks.append(f"[View {caption}]({name})")
        for gap in delivery["gaps"]:
            if gap["occurrence"] in ids or gap["occurrence"] == label:
                fact = (gap.get("fact") or "a fact that the record does not name").rstrip(". ")
                decision = (gap.get("decision") or "").rstrip(". ")
                impact = _gap_impact(row, gap)
                if impact == row.get("consequence"):
                    impact = None
                if not decision or decision in ((row.get("function") or "").rstrip(". "), _name(row).rstrip(". ")):
                    blocks.append(_sentences(impact, f"Verification needs evidence for {fact}"))
                else:
                    blocks.append(_sentences(f"The decision on “{decision}” needs evidence for {fact}", impact))
        action = row.get("action")
        if action == "retain":
            action = "Keep " + _name(row) if row.get("verdict") == "PASS" else None
        if action in {"resolve", "deferred", "excluded"}:
            action = None
        if allowed:
            blocks.append(_sentences(row.get("technique")))
            rationale = _sentences(row.get("rationale"))
            blocks.append(rationale and f"**Rationale.** {rationale}")
        if key in proposals:
            blocks.append("**Proposed correction.** " + _sentences(action, row["method"]))
            for number, step in enumerate(row.get("correction_steps", []), 1):
                blocks.append(f"{number}. **{text(step['operation'])}**\n\n   " +
                              _sentences(text(step["reason"]), step.get("check")))
        elif allowed and row.get("method"):
            blocks.append("**Method to investigate.** " + _sentences(row["method"]))
        elif action and (allowed or not explicit_scope) and row.get("verdict") != "FAIL":
            blocks.append(_sentences(action))
        elif action and row.get("scope_role") == "control" and not explicit_scope:
            blocks.append(_sentences("**Recorded control instruction.** " + action))
        suggestion = row.get("recommendation") if key in proposals else None
        selected = suggestion.get("alternative") if isinstance(suggestion, dict) else suggestion
        if selected:
            basis = suggestion.get("basis") if isinstance(suggestion, dict) else None
            found = _recommended_option(row)
            method = found.get("method") if found.get("method") != row.get("method") else None
            blocks.append(_sentences(f"**Recommendation.** {selected}", basis, method, found.get("reason"),
                                     *(f"Limit: {value}" for value in [found.get("limit") or found.get("limits")]
                                       if isinstance(value, str))))
            if found.get("feasible") is False:
                blocks.append(f"The record states that {selected} is not feasible.")
        options = row.get("alternatives", []) if allowed else []
        for option in ([options] if isinstance(options, str) else options):
            if isinstance(option, dict):
                if selected and selected == option.get("name"):
                    continue
                method = option.get("method") if option.get("method") != row.get("method") else None
                label = "Rejected alternative" if option.get("feasible") is False else "Alternative"
                blocks.append(_sentences(f"**{label}.** {option.get('name', '')}", method, option.get("reason"),
                                         *(f"Limit: {value}" for value in [option.get("limit") or option.get("limits")]
                                           if isinstance(value, str))))
            elif isinstance(option, str):
                blocks.append(_sentences(option))
        printed = " ".join(filter(None, blocks))
        for field, words in (("excluded_alternatives", "The record excludes"), ("open_alternatives", "The record leaves open")):
            for option in (row.get(field) or []) if allowed else []:
                reason = option.get("reason") if isinstance(option, dict) else None
                if isinstance(reason, str) and reason.strip() and reason.strip().rstrip(".") not in printed:
                    blocks.append(_sentences(f"{words} {option.get('name') or 'an option without a name'}", reason))
        policy = row.get("selection_policy") if allowed else None
        if key in proposals and shared_policy:
            policy = None
        interfaces = row.get("interfaces")
        if any(interfaces == item["locator"] for item in row["evidence"]):
            interfaces = None
        blocks.append(_sentences(row.get("conflict_policy"), policy, interfaces, row.get("retain")))
        blocks.append(_sentences(None if shared_method else row.get("check"), row.get("recovery"), row.get("continuation")))
        blocks.append(_sentences(row.get("notes"), row.get("calculations"), row.get("administration")))
        if row.get("calculation_annex"):
            target = "calculations" if plain else f"calculation-{anchors[key]}"
            blocks.append(f"[Calculation for {_name(row)}](#{target})")
        for field in ("identity", "evidence_status"):
            if row.get(field):
                blocks.append(str(row[field]))
    context = [_sentences(survey.get(k)) for k in ("units", "frame_definition", "exclude",
                                                    "hits_definition", "assembly_sequence")]
    if any(context):
        blocks.extend(["### Scope and measurement conditions", *context])
    assigned = [name for row in delivery["occurrences"] for name, _ in _illustrations(row)]
    for name in images if isinstance(images, dict) else ():
        if name not in assigned and name not in shown and name != presentation.get("overview_image"):
            if not not_shown(name, name if _figure(name, images) else "supplied reference"):
                blocks.append(f"[{name}]({name})")
    annexes = [row for row in rows if row.get("calculation_annex")]
    if annexes:
        blocks.append("## Calculations")
        for row in annexes:
            if not plain:
                blocks.append(f'<a id="calculation-{anchors[row["id"]]}"></a>')
            blocks.append(f"### {_name(row)}")
            blocks.append(_sentences(row["calculation_annex"]))
    if refused:
        receipt["figures_not_shown"] = refused
    return "\n\n".join(filter(None, blocks)), receipt


def _limit_flags(row):
    """The flags of a limit check that lacks an input which no gap of the report names. Another check adds none."""
    held = row.get("flags")
    if not isinstance(held, dict) or held.keys() < {"result", "information", "missing", "validity"}:
        return None
    named = {gap.get("fact") for gap in row.get("missing_facts") or []}
    return flags.sentence(held) if any(item.get("field") not in named for item in held["missing"]) else None


def _record_data(section, store):
    """The data of a section, read from its record when it names one. An unreadable record gives None."""
    if "record" not in section:
        return section.get("data") if type(section.get("data")) is dict else None
    try:
        data = operations.evidence_record(store, section)[0]
    except (KeyError, OSError, TypeError, ValueError):
        return None
    return data if type(data) is dict else None


PROVISIONAL = re.compile(r"\b(is|are|remains?|stays?)\s+provisional\b", re.I)


def plain_wording(markdown, kept=()):
    """Say in plain words that an item is open. Quotations and the `kept` texts of the user keep their words.

    Return the text and one gap for each sentence.
    """
    if not PROVISIONAL.search(markdown):
        return markdown, []
    matches = _editable_matches(markdown, PROVISIONAL, tuple(value for value in kept if isinstance(value, str)))

    def plain(match):
        return "need confirmation" if match[1].casefold() in {"are", "remain", "stay"} else "needs confirmation"

    gaps = []
    found = set()
    for match in matches:
        line_start = markdown.rfind("\n", 0, match.start()) + 1
        line_end = markdown.find("\n", match.end())
        if line_end == -1:
            line_end = len(markdown)
        line = markdown[line_start:line_end]
        cuts = [line_start, *(line_start + item.end() for item in re.finditer(r"(?<=[.!?])\s+", line)), line_end]
        for start, end in zip(cuts, cuts[1:]):
            if start <= match.start() < end and (start, end) not in found:
                found.add((start, end))
                local = [item for item in matches if start <= item.start() < end]
                reason = "The source does not confirm this conclusion. " + _replace_matches(
                    markdown[:end], local, plain)[start:].strip()
                gaps.append(dict(section="wording", kind="unsupported qualification",
                                 sentence=markdown[start:end].strip(), reason=reason))
                break
    return _replace_matches(markdown, matches, plain), gaps


def gap_label(gap):
    """The place of a gap: the number of its section, or the name of another part of the report."""
    section, kind = gap["section"], gap["kind"]
    label = f"Section {section + 1}" if type(section) is int else str(section).capitalize()
    return label if kind is None or str(kind).casefold() == label.casefold() else f"{label} ({kind})"


def _open_points(gaps, fields):
    """The gaps of the report and the supplied fields without a place, as text."""
    lines = []
    for gap in gaps:
        if gap["section"] == "figure":  # the item of the figure names it
            continue
        reason = ("the reason holds a path or an access value; the field gaps of the JSON view holds it"
                  if PRIVATE_VALUE.search(gap["reason"]) else gap["reason"].rstrip("."))
        lines.append(f"- {gap_label(gap)} — {reason}." + (f" Supplied: {gap['supplied']}." if gap.get("supplied") else ""))
    blocks = ["## Open points\n\nThe report identifies these open points:\n\n" + "\n".join(lines)] if lines else []
    if fields:
        blocks.append("## Supplied fields without a place in this report\n\n" + "\n".join(
            f"- {row['field']}: {public_value(row['value'], row['field'])} ({row['record']})" for row in fields))
    return "\n\n".join(blocks)


def report(request, *, settings=None, store=None, state=None, writer=None, cache=None, terminology=None,
           presentation_gaps=()):
    """Render supplied evidence and the project records that the sections name. Isolate section failures."""
    require(type(request) is dict, "request: expected report object")
    absent = [field for field in ("request_id",) if request.get(field) is None]
    request_id = None if absent else identifier(request["request_id"])
    original_request = request.get("original_request")
    if "report_id" in request:
        identifier(request["report_id"])
    view = request.get("view")
    response_context = request.get("response_context")
    proposed = response_context.get("writer_view") if isinstance(response_context, dict) else None
    supplied_sections = request.get("sections")
    if ("view" not in request and isinstance(proposed, str) and proposed in VIEW_SECTIONS and isinstance(supplied_sections, list) and supplied_sections
            and all(isinstance(row, dict) and row.get("kind") in VIEW_SECTIONS[proposed] for row in supplied_sections)):
        view = proposed
    typed = "view" in request or view is not None
    if typed:
        require(type(view) is str and view in VIEW_FIELDS, "request.view: unknown report view")
    fields = {**VIEW_FIELDS[view], **COMMON_FIELDS} if typed else {}
    delivery_fields = DELIVERY_FIELDS if ("delivery" in request or store is not None) else set()
    requested = set(unique(request.get("requested_fields", [])))
    require(not requested - (fields.keys() | delivery_fields | ({"assessment", "tolerance"} if view == "result" else set())),
            f"request.requested_fields: unknown fields {sorted(requested - fields.keys() - DELIVERY_FIELDS - GROUPS)!r}")
    layers = visibility_layers(request, settings, {**DELIVERY_RULES, **fields})
    role = request.get("role", "independent-technical-reviewer")
    stored_job = None
    if store is not None:
        state = store.snapshot() if state is None else state
        candidate = state["jobs"].get(request_id)
        if (candidate and candidate.get("session") == store.session and candidate.get("project") == store.key
                and candidate.get("actor") == store.actor):
            stored_job = candidate
        operations.components.require_skills(store, state, "engineering-format")
    if original_request is None and stored_job is not None:
        stored_questions = stored_job.get("request", {}).get("questions", [])
        if type(stored_questions) is list:
            question_texts = [question["question"] for question in stored_questions
                              if type(question) is dict and isinstance(question.get("question"), str)
                              and question["question"].strip() and printable(question["question"])]
            original_request = " ; ".join(question_texts) or f"Answer stored questions for request {request_id}."
    if original_request is None:
        absent.append("original_request")
    else:
        original_request = text(original_request)
    route = operations.route(role, "discussion", store=store, state=state)
    skill = operations.package.resolve(operations.package.manifest(), "engineering-format", None)
    digests = dict(route["skill_digests"], **{skill["id"]: digest(skill["content"])})
    raw_sections = request.get("sections", [])
    require(type(raw_sections) is list, "sections: expected a list")
    sections = list(entries(raw_sections)) if raw_sections else []
    presentation = request.get("report_choice") or {}
    if "section_order" in presentation:
        order = unique(presentation["section_order"])
        indexed = {text(row.get("id")): row for row in sections}
        require(len(indexed) == len(sections) and set(order) == set(indexed),
                "selected section order must cover each supplied section exactly once")
        sections = [indexed[key] for key in order]
    question_results = []
    investigation_result = request.get("investigation")
    questions = request.get("questions")
    if questions is None and stored_job is not None:
        context = stored_job.get("functional_context") or {}
        questions = stored_job.get("request", {}).get("questions")
        generated = context.get("questions") or questions or []
        follow_up = context.get("follow_up") or []
        if isinstance(generated, list) and isinstance(follow_up, list) and (generated or follow_up):
            existing = [q.get("id") for q in generated if isinstance(q, dict)]
            extra = [q for q in follow_up if isinstance(q, dict) and q.get("id") not in existing]
            fields_for_answer = {"id", "question", "evidence_requirement"}
            questions = [{k: v for k, v in q.items() if k in fields_for_answer}
                         if isinstance(q, dict) else q for q in generated + extra]
    if investigation_result is None and stored_job is not None:
        investigation_result = stored_job.get("evidence", {}).get("investigation")
    delivery_records = request.get("delivery")
    if (delivery_records is None and stored_job is not None
            and stored_job.get("status") == "VERIFIED"
            and type(stored_job.get("evidence")) is dict
            and "delivery" in stored_job["evidence"]):
        delivery_records = stored_job["evidence"]["delivery"]
    if questions is not None:
        evidence = request.get("required_evidence")
        revision = request.get("procedure_revision")
        if evidence is None and stored_job is not None:
            evidence = stored_job.get("evidence", {}).get("required_evidence", [])
            revision = stored_job.get("revision")
        question_results, answer_sections = answers_from_evidence(
            questions, evidence or [], procedure_revision=revision,
        )
        sections.extend(answer_sections)
    delivery = grouped_delivery(delivery_records) if delivery_records is not None else None
    if delivery is not None:
        requested_delivery = requested & DELIVERY_FIELDS
        optional = {"identity", "figure", "evidence_status", "notes", "calculations",
                    "calculation_annex", "administration"}
        delivery["selected_occurrences"] = [
            project_fields(row, DELIVERY_FIELDS, layers, requested_delivery, DELIVERY_FIELDS - optional,
                           hidden={"identity", "evidence_status", "administration"})
            for row in delivery["occurrences"]
        ]
    kinds = [s.get("kind") if isinstance(s, dict) else None for s in sections]
    output = []
    errors = [dict(section="request", kind="request", reason=f"The request states no {_listed(absent)}")] if absent else []
    errors.extend(dict(section="request", kind="presentation", reason=reason) for reason in presentation_gaps)
    if isinstance(response_context, dict) and isinstance(response_context.get("template_gap"), str):
        errors.append(dict(section="request", kind="template", reason=response_context["template_gap"]))
    review = request.get("engineering_review")
    if review is None and stored_job is not None and stored_job.get("status") == "VERIFIED":
        review = (stored_job.get("evidence") or {}).get("engineering_review")
    if not sections and questions is None and investigation_result is None and delivery is None and review is None:
        errors.append(dict(section="content", kind="content",
                           reason="The request holds no report section, question, investigation or delivery record"))
    if delivery is not None:
        errors += [dict(section="delivery", kind="delivery", occurrence=row["id"], reason=row["reason"]) for row in delivery["refused"]]
        for record in delivery["selected_occurrences"]:
            _reader_details(record, errors)
    fields_left = []
    report_diagnostics = []
    quotations = []
    reads = []
    image_links = []
    for i, section in enumerate(sections):
        kind = kinds[i]
        locator = f"sections[{i}]"
        if type(section) is dict and "images" in section:
            links = section["images"] if type(section["images"]) is list else [section["images"]]
            found = [dict(section=i, **image_link(store, link)) for link in links]
            image_links += found
            errors += [dict(section=i, kind="image", path=row["path"], reason=f"image {row['path']!r}: {row['reason']}")
                       for row in found if row["state"] == "failed"]
        replaced = None
        try:
            require(type(section) is dict and type(kind) is str, f"{locator}.kind: expected section kind")
            if "record" in section:
                data, read = operations.evidence_record(store, section)
                section = dict(section, data=data)
                reads.append(dict(section=i, **read))
            section_data = section.get("data")
            tolerance = section_data.get("tolerance") if type(section_data) is dict else None
            if (store is not None and typed and view == "result" and type(tolerance) is dict
                    and "range" in tolerance):
                operations.components.require_skills(store, state, "feature-tolerances")
            lookup_gap(section, store, state)
            if typed:
                require(kind in VIEW_SECTIONS[view] or (kind == "answer" and i >= len(raw_sections)), f"{locator}.kind: unsupported {view} section {kind!r}")
                vocabulary = replacement_map(section, locator)
                if kind == "answer":
                    result = {"markdown": answer(section["data"]), "record": section["data"],
                              "visible_fields": section["data"], "assessment_gap": None}
                else:
                    result = render_typed(view, section["data"], fields, layers, requested, vocabulary, f"{locator}.data")
                if "quotation" in result["visible_fields"]:
                    quotations.append(result["visible_fields"]["quotation"])
            else:
                if vocabulary := replacement_map(section, locator):
                    data, replaced = replace_prose(kind, section["data"], vocabulary)
                    section = dict(section, data=data)
                if kind == "comparison" and "capabilities" in kinds:
                    require("capabilities" in kinds[:i], "inventory precedes comparison")
                if kind == "decision":
                    # A receipt in a capabilities section of the same report serves a decision too.
                    held = [item for earlier in sections if type(earlier) is dict and earlier.get("kind") == "capabilities"
                            for item in (_record_data(earlier, store) or {}).get("items", [])]
                    own = section["data"].get("items", [])
                    names_held = {item.get("name") for item in own}
                    section = dict(section, data=dict(section["data"], items=[
                        *own, *(item for item in held if item.get("name") not in names_held)]))
                if (
                    kind == "claim"
                    and section["data"].get("kind") == "proposal"
                    and "comparison" in kinds
                ):
                    require("comparison" in kinds[:i], "compare before recommending")
                result = (pipeline(section["data"], structured=True, locator=f"{locator}.data") if kind == "pipeline"
                          else claim(section["data"], structured=True) if kind == "claim" else RENDERERS[kind](section["data"]))
                if kind == "claim" and section["data"].get("kind") == "passage":
                    quotations.append(section["data"]["answer"])
            fields_left += [dict(row, record=f"section {i + 1}")
                            for row in (unplaced(section["data"], SECTION_FIELDS[kind])
                                        if not typed or kind == "answer" else
                                        [row for side in ("observed", "expected") if view == "inspection"
                                         for row in unplaced(section["data"].get(side), OBSERVATION_FIELDS, side)])]
            result = dict(markdown=result) if type(result) is str else result
            output.append(dict(result, vocabulary=replaced) if replaced else result)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            gap = dict(section=i, kind=kind,
                       reason="comparison scope differs" if hasattr(error, "differences") else reason_of(error))
            held = section.get("data") if type(section) is dict else None
            if isinstance(error, KeyError) and type(held) is dict and held:
                gap["supplied"] = "; ".join(f"{key} = {public_value(value)}" for key, value in held.items())
            if hasattr(error, "differences"):
                gap["differences"] = error.differences
                gap["structured_differences"] = error.structured_differences
                report_diagnostics.extend(error.differences)
            errors.append(gap)
            output.append(dict(markdown="", gap=gap["reason"]))
    markdown = "\n\n".join(x["markdown"] for x in output if x["markdown"])
    named = any(type(section) is dict and "record" in section for section in sections)
    writing = None
    if delivery is not None:
        survey = request.get("survey") or {}
        use = request.get("report_choice") or {}
        intention = request.get("purpose") or (use.get("scope") or {}).get("purpose") or original_request
        selected = {}
        if isinstance(survey, dict) and project_fields({"survey": True}, {"survey"}, layers, set(), set()):
            selected = project_fields(survey, {"units", "frame_definition", "assumptions", "exclude",
                                                "hits_definition", "assembly_sequence", "images"},
                                      layers, set(), set())
        rendered, writing = delivery_markdown(
            delivery, writer=writer, cache=cache, terminology=terminology,
            intention=intention, survey=selected, requested=requested, presentation=use,
            subject=request.get("subject"), conclusion=request.get("conclusion"),
            images_hidden=isinstance(survey, dict) and "images" in survey and "images" not in selected)
        errors += writing.pop("figures_not_shown", [])
        for row in delivery["occurrences"]:
            fields_left += [dict(found, record=_name(row)) for found in unplaced(
                {key: value for key, value in row.items() if key != "flags"}, OCCURRENCE_FIELDS)]
        markdown = "\n\n".join(filter(None, (rendered, markdown)))
    if investigation_result is not None:
        try:
            investigation_markdown = investigation_summary(investigation_result, reader=delivery is not None)
            disposition = investigation_result.get("disposition", {})
            show_details = project_fields(dict(investigation_details=True), {"investigation_details"},
                                          layers, set(), set())
            if (delivery and not show_details and not disposition.get("conflicts")
                    and not investigation_result.get("method_conflicts")
                    and not investigation_result.get("missing_groups")
                    and not disposition.get("differences")
                    and not any(gap.get("reason") != BASIS_DIFFERS or not {"scope", "conditions"}.issuperset(gap.get("differs", ()))
                                for gap in disposition.get("gaps", []))):
                investigation_markdown = ("The measurements apply to different scopes. "
                                          "The report compares values within one scope only."
                                          if disposition.get("gaps") else "")
            markdown = "\n\n".join(filter(None, (markdown, investigation_markdown)))
            fields_left += [dict(row, record="investigation") for row in unplaced(investigation_result, INVESTIGATION_FIELDS)]
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            errors.append(dict(section="investigation", kind="investigation", reason=reason_of(error)))
    try:
        markdown = "\n\n".join(filter(None, (markdown, investigation_question_notes(question_results))))
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        errors.append(dict(section="questions", kind="questions", reason=reason_of(error)))
    if report_diagnostics:
        markdown = "\n\n".join(filter(None, (markdown, "Comparison discrepancy — " + "; ".join(report_diagnostics))))
    unresolved = [row for row in question_results if row.get("status") != "ANSWERED"]
    if unresolved:
        grouped = {}
        for row in unresolved:
            reason = text(row.get("reason", "evidence unavailable"))
            lookup = row.get("next_lookup")
            tool = lookup.get("tool") if type(lookup) is dict and isinstance(lookup.get("tool"), str) else None
            grouped.setdefault((reason, tool), []).append(row.get("id", "unknown ID"))
        gap_text = "\n\n".join(
            f"{'Unresolved question' if len(identifiers) == 1 else 'Unresolved questions'} "
            f"{', '.join(identifiers)}: {reason}."
            + (f" Next lookup: {tool}." if tool else "")
            for (reason, tool), identifiers in grouped.items()
        )
        markdown = "\n\n".join(filter(None, (markdown, gap_text)))
    conflicts = []
    if store is not None and stored_job is not None:
        conflict = operations.current_job_conflict(store, state, stored_job)
        if conflict:
            notice = operations.conflict_notice(conflict, stored_job)
            conflicts.append(dict(id=conflict["id"], notice=notice,
                                  projection=conflict,
                                  status_command=f"eng_sk status {request_id} --detail task"))
            markdown = "## Receipt conflict\n\n" + notice + ("\n\n" + markdown if markdown else "")
    decided = None
    if store is not None and stored_job is not None:
        decided = decision_summary(store, state, request_id, operations.PRIVATE_TEXT)
        note = [f"Recorded decisions: {decided['total']}. The complete chain to each source: `{decided['command']}`."]
        markdown = "\n\n".join(filter(None, (markdown, *note, *map(warning_text, decided["warnings"]))))
    assessed, bibliography = None, ""
    if review is not None:
        from . import engineering_review
        try:
            require(isinstance(review, dict), "engineering_review needs a record")
            review_text, assessed = engineering_review.assess(review, project=store, layers=layers)
            body, split, works = review_text.rpartition("\n## Bibliography\n")
            if split:
                bibliography = split + works
            markdown = "\n\n".join(filter(None, (body if split else review_text, markdown)))
            errors.extend(dict(section="engineering review", kind="evidence", reason=reason)
                          for reason in assessed["gaps"])
        except engineering_review.ERRORS as exc:
            errors.append(dict(section="engineering review", kind="evidence",
                               reason="Review input unavailable. Check inventory and method records. " + type(exc).__name__))
    markdown, wording = plain_wording(markdown, (
        original_request, *(row.get("question") for row in (questions if isinstance(questions, list) else ()) if isinstance(row, dict))))
    errors += wording
    language = _available_language() if markdown and not absent else None
    if markdown and not absent and language is None:
        errors.append(dict(section="wording", kind="language review",
                           reason="Restore the controlled language checker and review the original text."))
    if language is not None:
        review_inventory = language["inventory"](dict(text=markdown))
        for gap in review_inventory["gaps"]:
            if gap["reason"] in {"unmatched_math_delimiter", "unmatched_code_delimiter", "unclosed_code_fence"}:
                errors.append(dict(section="wording", kind="literal coverage",
                                   reason=f"{gap['path']} — {gap['reason'].replace('_', ' ')}. "
                                          "Review the delimiter and keep the affected text."))
    draft = None
    if absent:
        errors[0]["reason"] += ". The language review did not run"
    rendered_gaps = (assessed or {}).get("coverage", {}).get("gaps", [])
    additional = [g for g in errors if g["section"] != "engineering review" or g["reason"] not in rendered_gaps]
    markdown = "\n\n".join(filter(None, (markdown, _open_points(additional, fields_left))))
    if delivery is not None:
        supplements = project_fields(request, {"sources"}, layers, set(), set()).get("sources", [])
        markdown += "\n\n" + _bibliography(delivery["selected_occurrences"], supplements,
                                               markdown_only=presentation.get("markdown_only") is True)
    if bibliography:
        markdown += "\n" + bibliography
    if language is not None:
        draft = language["review"](
            dict(
                text=markdown,
                request_id=request_id,
                owner="engineering-writing",
                original_request=original_request,
                **({"protected": language["quotation_spans"](markdown, quotations)} if quotations else {}),
            )
        )
    return dict(
        # A gap of the wording, of a figure, of a linked image or of an absent request field leaves each result of the report in place.
        status="BLOCKED"
        if any(gap["section"] not in ("wording", "figure", "request", "engineering review") and gap["kind"] != "image" for gap in errors)
        else "REVIEW"
        if errors or fields_left or unresolved or any(o.get("complete") is False for o in output)
        or (investigation_result is not None
            and investigation_result.get("disposition", {}).get("status") != "PASS")
        or (delivery is not None and (delivery["gaps"] or delivery["conflicts"] or delivery["open_items"]))
        else "RENDERED",
        route=digests,
        **({"engineering_review": assessed} if assessed is not None else {}),
        sections=output,
        question_results=question_results,
        investigation=investigation_result,
        delivery=delivery,
        **({"writing": writing} if writing is not None else {}),
        markdown=markdown,
        gaps=errors,
        **({"unplaced": fields_left} if fields_left else {}),
        draft=draft,
        receipt_conflicts=conflicts,
        **({"evidence": reads} if named else {}),
        **({"image_links": image_links} if image_links else {}),
        **({"decisions": decided} if decided is not None else {}),
        scope=("Checks supplied records and the named project records only." if named else "Checks supplied records only.")
        + " Review sources, engineering interpretation and prose separately.",
    )


def emit_markdown(result, stdout, stderr):
    status = 1 if result["status"] == "BLOCKED" else 0
    if result["markdown"]:
        print(result["markdown"], file=stdout)
    for gap in result["gaps"]:
        print(f"{gap_label(gap)} — {gap['reason']}", file=stderr)
    return status

"""Render one decision review from caller-supplied evidence. No lookup or new judgment."""
from collections import Counter
import html
import re
from urllib.parse import urlsplit

from . import flags
from .state import prose_key


def _list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def _map(value):
    return value if isinstance(value, dict) else {}


def _text(value):
    """Treat evidence as inert prose. Never pass a record to a JSON-to-prose fallback."""
    from .reporting import public_value
    if isinstance(value, list):
        return " · ".join(filter(None, map(_text, value)))
    if isinstance(value, dict):
        return _text(value.get("text"))
    if type(value) not in (str, int, float):
        return ""
    clean = public_value(value)
    if clean == "[withheld]":
        return ""
    return re.sub(r"([\\\[\]_*~|#!])", r"\\\1", html.escape(clean, quote=False))


def _id(value):
    return value.strip() if isinstance(value, str) else ""


def _layout(review, item, gaps):
    """A project may order material differently. Templates never remove obligations."""
    matches = []
    for template in map(_map, _list(review.get("templates"))):
        if template.get("layout") not in ("evidence", "brief", "decision") or not template.get("id"):
            continue
        if template.get("private") or template.get("permitted", True) is not True or template.get("current", True) is not True:
            continue
        if any(template[k] != review.get(k) for k in ("project", "purpose", "revision") if k in template):
            continue
        if "discipline" in template and template["discipline"] != item.get("discipline"):
            continue
        if "audience" in template and prose_key(template["audience"]) != prose_key(review.get("audience")):
            continue
        matches.append(template)
    if len(matches) == 1:
        return matches[0]
    if matches:
        gaps.append("Competing report templates require a project decision")
    if prose_key(review.get("audience")) in ("owner", "management", "executive"):
        return dict(layout="brief")
    return dict(layout="evidence" if prose_key(review.get("purpose")) in ("audit", "inspection") else "decision")


def _reference(entry, gaps):
    from .reporting import PRIVATE_VALUE
    title = _text(entry.get("name") or entry.get("title"))
    locator = _text(entry.get("locator"))
    if not title or not locator:
        gaps.append("Missing source name or locator for " + (_text(entry.get("id")) or "an unnamed source"))
    url = entry.get("url")
    if url:
        try:
            target = urlsplit(url)
            if (target.scheme in ("https", "http") and target.hostname and not target.username
                    and not target.password and not PRIVATE_VALUE.search(url)
                    and not re.search(r"[\s\\<>()\[\]]", url)):
                title = f"[{title or 'Source'}]({url})"
            else:
                gaps.append("Unavailable link for " + title)
        except (ValueError, AttributeError, TypeError):
            gaps.append("Malformed source link for " + title)
    return " · ".join(filter(None, [title, _text(entry.get("author")), _text(entry.get("edition")),
                                    _text(entry.get("year")), locator]))


def _pictures(item, images, gaps):
    from .reporting import figure_issue
    for pic in map(_map, _list(item.get("illustrations"))):
        if pic.get("private") or pic.get("permitted", True) is not True or pic.get("relevant") is not True:
            continue
        role, caption, name = pic.get("role"), _text(pic.get("caption")), pic.get("path")
        if (role not in ("overview", "location", "detail") or not caption or not isinstance(name, str)
                or figure_issue(name, {name: images.get(name, pic.get("sha256"))})
                or name in images and pic.get("sha256", images[name]) != images[name]):
            gaps.append("Missing or invalid illustration for " + _text(item.get("subject")))
            continue
        yield f"![{role.capitalize()} · {caption}]({name})"


def _calculation(value):
    if not isinstance(value, dict):
        return _text(value)
    parts = []
    for key in ("method", "inputs", "formula", "result", "unit", "uncertainty", "conditions", "text"):
        raw = value.get(key)
        if key == "inputs" and isinstance(raw, dict):
            shown = ", ".join(f"{_text(k)} = {_text(v)}" for k, v in raw.items() if _text(k) and _text(v))
        else:
            shown = _text(raw)
        if shown:
            parts.append(f"**{key.capitalize()}.** {shown}")
    return " ".join(parts)


def _checks(item, check, quick):
    """Distinguish a software check from a numerical limit and physical validation."""
    for ticket in map(_map, _list(check.get("checks"))):
        values = [_text(ticket.get(k)) for k in ("caller", "phase", "test", "result", "runs")]
        if any(values):
            yield "**Software check.** " + " · ".join(filter(None, values))
    coverage = _map(check.get("coverage"))
    if coverage:
        fields = [f"{label} {_text(coverage[k])}" for k, label in (
            ("affected", "affected callers"), ("tickets", "tickets"), ("evaluated", "checks run"),
            ("passed", "checks that passed")) if _text(coverage.get(k))]
        if fields:
            yield "**Software coverage.** " + " · ".join(fields)
    physical = _map(item.get("physical")) or _map(check.get("evidence"))
    observation = _map(physical.get("observation"))
    procedure = _map(physical.get("procedure"))
    if observation:
        number = " ".join(filter(None, (_text(observation.get("value")), _text(observation.get("unit")))))
        values = [" ".join(filter(None, (_text(observation.get("kind")).capitalize(),
                                         _text(observation.get("quantity")), number)))]
        uncertainty = observation.get("uncertainty")
        if isinstance(uncertainty, dict):
            uncertainty = [f"{k} {_text(v)}" for k, v in uncertainty.items() if k in ("lower", "upper", "value", "unit")]
        if _text(uncertainty):
            values.append(("uncertainty " + _text(uncertainty) + " " + _text(observation.get("unit"))).strip())
        values += [_text(observation.get("source")), _text(observation.get("calculation"))]
        yield "**Observation.** " + " · ".join(filter(None, values))
    if procedure:
        values = [_text(procedure.get(k)) for k in ("method", "revision", "source", "datum", "schedule", "exception")]
        conditions = _map(procedure.get("conditions"))
        values.extend(f"{_text(k)} = {_text(v)}" for k, v in conditions.items() if _text(v))
        yield "**Procedure.** " + " · ".join(filter(None, values))
    for comparison in map(_map, _list(check.get("comparisons"))):
        limit = _map(comparison.get("limit"))
        relation = {("min", True): "at least", ("min", False): "more than",
                    ("max", True): "at most", ("max", False): "less than"}
        side, inclusive = _id(limit.get("side")), limit.get("inclusive")
        meaning = relation.get((side, inclusive)) if type(inclusive) is bool else None
        name = _text(procedure.get("quantity")) or _text(item.get("subject"))
        amount = " ".join(filter(None, (_text(limit.get("value")), _text(limit.get("unit", procedure.get("unit"))))))
        statement = (f"The procedure requires {name} of {meaning} {amount}."
                     if meaning and amount else f"The limit lacks a complete comparison rule for {name}.")
        verdict = _id(comparison.get("result"))
        outcome = {"PASS": "The observation meets this limit.", "FAIL": "The observation violates this limit.",
                   "INCONCLUSIVE": "The uncertainty interval crosses this limit.",
                   "UNKNOWN": "The check lacks comparable evidence."}.get(verdict, "")
        if (observation and _text(observation.get("value")) and meaning and amount
                and verdict == check.get("result") == "FAIL"):
            quick.append(f"The {name} check failed. The observation gives {number}. The procedure requires {meaning} {amount}.")
        yield "**Numerical check.** " + " ".join(filter(None, (statement, outcome, _text(limit.get("source")))))
    for key, label in (("physical_validation", "Physical validation"), ("owner_acceptance", "Owner acceptance")):
        if _text(check.get(key)):
            yield f"**{label}.** " + _text(check[key])


def compose(review, rows):
    """Return Markdown and coverage from the same pass, retaining competing readings."""
    rows = list(rows)
    inventory = {_id(_map(i).get("id") if isinstance(i, dict) else i) for i in _list(review.get("inventory"))}
    inventory.discard("")
    counts, gaps, details, annex, layouts = Counter(), [], [], [], []
    sources, bibliography = {}, []
    for entry in map(_map, _list(review.get("sources"))):
        if entry.get("private") or entry.get("permitted", True) is not True:
            continue
        key = _id(entry.get("id"))
        reference = _reference(entry, gaps)
        if reference:
            bibliography.append(reference)
            if key:
                sources.setdefault(key, []).append((reference, entry))

    def cite(keys):
        names = []
        for key in dict.fromkeys(map(_id, _list(keys))):
            found = sources.get(key, [])
            if len(found) != 1:
                gaps.append(("Ambiguous" if found else "Missing") + " source " + (_text(key) or "identifier"))
            names.extend(ref for ref, _ in found)
        return " · ".join(names)

    def shown(label, value):
        return [f"**{label}.** {value}"] if value else []

    seen, body, subjects = set(), [], {}
    inline_gaps = set()
    failures = []
    for item in map(_map, rows):
        if item.get("private") or item.get("permitted", True) is not True:
            continue
        before = len(gaps)
        ident = _id(item.get("id"))
        subject = _text(item.get("subject"))
        if not subject or _id(item.get("subject")).upper() in flags.RESULT:
            subject = _text(item.get("requirement")) or "Item without a subject"
            gaps.append("Missing subject for " + (_text(ident) or subject))
        if ident and ident in seen:
            gaps.append("Duplicate decision for " + subject)
        if ident:
            seen.add(ident)
        template = _layout(review, item, gaps)
        layout = template["layout"]
        layouts.append(layout)
        check = _map(item.get("check"))
        result = _id(check.get("result"))
        if result not in flags.RESULT:
            result = "UNKNOWN"
            gaps.append("Missing check result for " + subject)
        counts[result] += 1
        subjects.setdefault(result, []).append(subject)
        decision = []
        facts = list(_checks(item, check, failures))
        if template.get("id"):
            facts += shown("Report template", _text(template["id"]) + " " + cite(template.get("source")))
        for evidence in map(_map, _list(item.get("evidence"))):
            if evidence.get("private") or evidence.get("permitted", True) is not True:
                continue
            kind = _text(evidence.get("kind")).replace(r"\_", " ")
            text = _text(evidence.get("text"))
            if not text or not kind:
                gaps.append("Missing evidence type or text for " + subject)
            if text:
                names = cite(evidence.get("sources", evidence.get("source")))
                if _text(evidence.get("basis")):
                    text += " — " + _text(evidence["basis"])
                facts += shown(kind[:1].upper() + kind[1:] if kind else "Unclassified evidence",
                               text + (" — " + names if names else ""))
        facts += shown("Contrary evidence", _text(item.get("counterevidence")))
        facts += shown("Resolution", _text(item.get("resolution")))
        facts += shown("Sources", cite(item.get("sources")))
        facts.extend(_pictures(item, _map(review.get("images")), gaps))
        calculation = _calculation(item.get("calculation"))
        if calculation:
            annex.append(f"### {subject}\n\n{calculation}")
            facts.append("The calculation annex gives the method or values for this item.")
        elif "calculation" in item:
            gaps.append("Missing calculation details for " + subject)
        for key, label in (("reasoning", "Reasoning"), ("alternatives", "Alternatives"),
                           ("proposition", "Proposition"), ("keep_reason", "Reason to retain the current choice"),
                           ("verification", "Verification")):
            decision += shown(label, _text(item.get(key)))
        missing = [v for v in map(_text, _list(item.get("missing")) + _list(check.get("gaps"))) if v]
        inline_gaps.update(f"{subject} — {v}" for v in missing)
        gaps.extend(f"{subject} — {v}" for v in missing)
        info = "INCOMPLETE" if len(gaps) > before or check.get("information") == "INCOMPLETE" else "COMPLETE"
        validity = [_id(v.get("validity")) for v in map(_map, _list(check.get("validity")))
                    if _id(v.get("validity")) in flags.VALIDITY]
        for key in map(_id, _list(item.get("sources"))):
            for _, entry in sources.get(key, []):
                try:
                    record = flags.validity(entry, review.get("date"))
                    values = [record["validity"]]
                    if record["start"]:
                        values.append("from " + _text(record["start"]))
                    if record["last_valid_day"]:
                        values.append("through " + _text(record["last_valid_day"]))
                    validity.append(" ".join(values))
                except (TypeError, ValueError):
                    gaps.append("Invalid date for " + subject)
                    info = "INCOMPLETE"
        validity_text = ", ".join(dict.fromkeys(validity)) or ("NO_DATE_IN_SOURCE" if review.get("date") else "NO_DATE_IN_QUESTION")
        heading = [f"## {subject}", *shown("Requirement", _text(item.get("requirement"))),
                   *shown("Conclusion", _text(item.get("conclusion")) or flags.RESULT[result]["definition"]),
                   f"**Check.** {result} · {info} · {validity_text}"]
        if missing:
            heading += shown("Missing evidence", " · ".join(dict.fromkeys(missing)))
        if layout == "brief" and facts:
            details.extend([f"### {subject}", *facts])
            facts = []
        annex_block = facts + decision if layout == "evidence" else decision + facts
        body.extend([*heading, *annex_block])

    omitted = sorted(inventory - seen)
    gaps.extend("No report entry for " + _text(k) for k in omitted)
    summary = ". ".join(f"{counts[status]} {status} — {', '.join(subjects[status])}"
                        for status in sorted(counts, key=lambda x: x == "PASS")) or "No checks"
    quick = " ".join(dict.fromkeys(filter(None, [*failures, _text(review.get("conclusion"))])))
    if not quick:
        quick = next((f"{_text(r.get('subject'))} — {_text(r.get('conclusion'))}" for r in map(_map, rows)
                      if not r.get("private") and r.get("permitted", True) is True
                      and _text(r.get("subject")) and _text(r.get("conclusion"))
                      and _map(r.get("check")).get("result") != "PASS"), "")
    if not quick and counts and len(counts) == 1:
        quick = flags.RESULT[next(iter(counts))]["definition"]
    intro = ["# " + (_text(review.get("subject")) or "Review without a subject"),
             *shown("Intention", _text(review.get("intention")) or "The request gives no intention."),
             *shown("Result", summary),
             *shown("Quick conclusion", quick or
                    ("The checks cover the listed requirements only." if counts else "No result supports a decision."))]
    lines = intro + body
    if details:
        lines.extend(["## Evidence for each decision", *details])
    retained = []
    for previous in map(_map, _list(review.get("history"))):
        if previous.get("private") or previous.get("permitted", True) is not True or previous.get("applicable", True) is not True:
            continue
        message = _text(previous.get("text"))
        if not message:
            gaps.append("An earlier finding lacks readable text")
            continue
        title = _text(previous.get("subject")) or "Earlier finding"
        retained.append(f"### {title}\n\n{message}")
        retained.extend(shown("Earlier sources", cite(previous.get("sources"))))
    if retained:
        lines.extend(["## Earlier findings", *retained])
    additional = [g for g in dict.fromkeys(gaps) if g not in inline_gaps]
    if additional:
        lines.extend(["## Evidence gaps", *additional])
    if annex:
        lines.extend(["## Calculation annex", *annex])
    if bibliography:
        lines.extend(["## Bibliography", *dict.fromkeys(bibliography)])
    return "\n\n".join(lines) + "\n", dict(expected=len(inventory), rendered=len(seen), omitted=omitted,
                                             gaps=list(dict.fromkeys(gaps)), layouts=layouts,
                                             retained_history=sum(s.startswith("### ") for s in retained))


def render(review, rows):
    return compose(review, rows)[0]

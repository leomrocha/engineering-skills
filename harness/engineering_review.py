"""Reconcile an independent requirements list with method evidence before rendering."""
from collections import defaultdict
from . import reporting
from .state import digest

KINDS = {"measurement", "source-claim", "assumption", "calculation", "inference", "decision",
         "observation", "owner-decision", "counterevidence"}
ERRORS = (ValueError, KeyError, TypeError, ArithmeticError, AttributeError, OSError, IndexError)


def _text(x):
    return isinstance(x, str) and bool(x.strip()) and not reporting.PRIVATE_VALUE.search(x)


def _list(x):
    return x if isinstance(x, list) else []


def _index(values, name, gaps):
    found = defaultdict(list)
    for pos, entry in enumerate(_list(values)):
        if not isinstance(entry, dict) or not _text(entry.get("id")):
            gaps.append(f"{name} entry {pos+1} needs an identifier")
            continue
        found[entry["id"]].append(entry)
    return found


def _delivery(item):
    """Check receipt scope only. A matching receipt cannot qualify a software change."""
    scope = item.get("delivery_scope")
    keys = ("project", "event", "revision", "consumer")
    if not isinstance(scope, dict) or not all(_text(scope.get(k)) for k in keys):
        return dict(result="UNKNOWN", gaps=["expected project, event, revision and consumer"])
    seen = set()
    for receipt in _list(item.get("receipts")):
        if (isinstance(receipt, dict) and all(receipt.get(k) == scope[k] for k in keys)
                and _text(receipt.get("locator")) and type(receipt.get("delivered")) is bool):
            seen.add(receipt["delivered"])
    if not seen:
        return dict(result="UNKNOWN", gaps=["a matching host acknowledgment"])
    if len(seen) > 1:
        return dict(result="CONFLICT", gaps=["resolution of incompatible acknowledgments"])
    return dict(result="PASS" if True in seen else "FAIL", gaps=[])


def _method(item):
    if item.get("method") == "event-delivery":
        return _delivery(item)
    if item.get("discipline") == "software":
        from .software_checks import check
    elif item.get("physical") is not None:
        from .discipline_checks import check
    else:
        return dict(result="UNKNOWN", gaps=["applicable method and criteria"])
    return check(item)


def _need(item, project):
    """Report a scoped need without dispatching from a read-only report."""
    from . import acquisition, acquisition_policy
    raw = item.get("need")
    if not isinstance(raw, dict):
        return None
    data = {k: raw[k] for k in acquisition.FIELDS if k in raw}
    data.update(requirement=item["requirement"], discipline=item["discipline"])
    if project is None:
        return dict(diagnosis=acquisition.diagnose(data))
    data["project"] = project.key
    data["key"] = acquisition_policy.key(data)
    policy = acquisition_policy.resolve(acquisition.settings(project), data)
    diagnosis = acquisition.diagnose(data)
    if (policy["mode"] != "ask" or policy["errors"] or "search" in policy["refusals"]
            or "search" in policy["approvals"]):
        diagnosis["proposal"] = None
    return dict(key=data["key"], mode=policy["mode"], diagnosis=diagnosis, authority="NONE")


def _check(item, duty, sources, project):
    missing = []
    for field in ("subject", "discipline", "requirement"):
        if not _text(item.get(field)):
            missing.append(field)
        elif duty.get(field) != item[field]:
            missing.append("inventory " + field)
    for field in ("method", "conditions", "revision", "procedure_id", "procedure_revision"):
        if field in duty and duty[field] != item.get(field):
            missing.append("inventory " + field)
    if item.get("method") == "event-delivery" and (duty.get("method") != "event-delivery"
            or duty.get("delivery_scope") != item.get("delivery_scope")
            or "software" in item or "physical" in item):
        missing.append("independent delivery requirement")
    if item.get("discipline") == "software" and "physical" in item or (
            item.get("discipline") != "software" and "software" in item):
        missing.append("each discipline requires its own item")
    wrong = bool(missing)
    refs = _list(item.get("sources"))
    if not refs or any(not _text(k) or k not in sources for k in refs):
        missing.append("source name and locator")
    evidence = _list(item.get("evidence"))
    if not evidence:
        missing.append("evidence")
    for e in evidence:
        if not isinstance(e, dict) or e.get("kind") not in KINDS or not _text(e.get("text")):
            missing.append("evidence type and statement")
        elif e["kind"] == "source-claim" and (e.get("source") not in refs or not _text(e.get("source"))):
            missing.append("source claim reference")
        elif e["kind"] in ("calculation", "inference") and not _text(e.get("basis")):
            missing.append(e["kind"] + " basis")
    if "required" in duty and not isinstance(duty["required"], list):
        missing.append("invalid obligation list")
    for key in _list(duty.get("required")):
        if not _text(key) or item.get(key) in (None, "", [], {}):
            missing.append(key if _text(key) else "invalid obligation")
    if "calculation" in _list(duty.get("required")) and item.get("calculation") and not isinstance(item["calculation"], dict):
        missing.append("calculation inputs and method")
    if "calculation" in _list(duty.get("required")) and isinstance(item.get("calculation"), dict):
        for k in ("inputs", "method", "result", "unit"):
            if item["calculation"].get(k) in (None, "", [], {}):
                missing.append("calculation " + k)
    if wrong:
        check = dict(result="UNKNOWN", gaps=["method scope"])
    else:
        try:
            check = _method(item)
        except ERRORS:
            check = dict(result="UNKNOWN", gaps=["unreadable method evidence"])
    missing.extend(check["gaps"])
    if not check["gaps"] and check["result"] not in ("PASS", "FAIL"):
        missing.append("conclusive method result")
    if item.get("verdict") and item["verdict"] != check["result"]:
        missing.append("stated verdict differs from the method")
    if item.get("counterevidence") and not _text(item.get("resolution")):
        missing.append("resolution of contrary evidence")
    for key in ("reasoning", "conclusion", "verification"):
        if not _text(item.get(key)):
            missing.append(key)
    if not _list(item.get("alternatives")) or not all(_text(v) for v in item["alternatives"]):
        missing.append("alternatives")
    if not any(_text(item.get(k)) for k in ("proposition", "keep_reason")):
        missing.append("proposition or reason to keep")
    if missing and item.get("need"):
        try:
            check["need"] = _need(item, project)
        except ERRORS:
            missing.append("knowledge settings or evidence")
    return check, list(dict.fromkeys(missing))


def _projection(item, layers):
    names = {"illustrations":"images", "reasoning":"rationale", "proposition":"recommendation",
             "calculation":"calculations", "counterevidence":"competing_evidence", "keep_reason":"retain"}
    result = {}
    for key, value in item.items():
        field = names.get(key, key)
        if key in ("software", "physical", "need", "check", "missing", "private"):
            continue
        if reporting.project_fields({**item, field:value}, {field}, layers, set(), set()):
            result[key] = value
    return result


def assess(review, *, project=None, layers=()):
    from . import decision_report
    gaps, rows, results = [], [], []
    for field in ("subject", "intention", "audience", "purpose"):
        if not _text(review.get(field)):
            gaps.append("review needs " + field)
    inventory = _index(review.get("inventory"), "inventory", gaps)
    items = _index(review.get("items"), "decision", gaps)
    refs = _index(review.get("sources"), "bibliography", gaps)
    sources = {k for k, entries in refs.items() if len(entries) == 1 and
               all(_text(entries[0].get(x)) for x in ("name", "locator")) and not entries[0].get("private")}
    if not inventory:
        gaps.append("independent requirement inventory")
    public_ids = []
    for ident in dict.fromkeys([*inventory, *items]):
        expected, actual = inventory.get(ident, []), items.get(ident, [])
        duty = expected[0] if expected else {}
        item = actual[0] if actual else duty
        missing = []
        if not expected:
            missing.append("unlisted decision")
        if not actual:
            missing.append("missing decision")
        if len(expected) > 1 or len(actual) > 1:
            missing.append("ambiguous identifier")
        if any(record.get("private") or record.get("permitted", True) is not True for record in expected + actual):
            gaps.append("private decision requires separate review")
            continue
        if expected:
            public_ids.append(ident)
        if "date" in review:
            if "date" in item and item["date"] != review["date"]:
                missing.append("question date differs")
            item = dict(item, date=review["date"])
        if missing:
            check = dict(result="UNKNOWN", gaps=missing)
        else:
            try:
                check, missing = _check(item, duty, sources, project)
            except ERRORS:
                missing = ["unreadable decision evidence"]
                check = dict(result="UNKNOWN", gaps=missing)
        visible = _projection(item, layers)
        if "subject" not in visible:
            gaps.append("decision lacks a visible subject")
            continue
        public = {k: check[k] for k in ("result", "information", "validity", "gaps") if k in check}
        if "evidence" in visible:
            visible["evidence"] = [dict(e) for e in _list(visible["evidence"]) if isinstance(e, dict)
                                   and not e.get("private") and e.get("permitted", True) is True]
            if "sources" not in visible:
                for entry in visible["evidence"]:
                    entry.pop("source", None)
                    entry.pop("sources", None)
            if "coverage" in check:
                public["coverage"] = check["coverage"]
                public["checks"] = [{k: test[k] for k in ("ticket", "caller", "phase", "result", "test")}
                                    for test in check["checks"]]
            if "comparisons" in check and all(reporting.project_fields({field:True}, {field}, layers, set(), set())
                                                for field in ("sources","conditions","calculations","units")):
                public.update(comparisons=check["comparisons"], evidence=check["evidence"],
                              physical_validation=check["physical_validation"])
        if project is not None and visible.get("illustrations"):
            verified = []
            for picture in _list(visible["illustrations"]):
                if (not isinstance(picture, dict) or picture.get("relevant") is not True
                        or picture.get("private") or picture.get("permitted", True) is not True):
                    continue
                link = reporting.image_link(project, {k:picture[k] for k in ("path","sha256") if k in picture})
                if link["state"] == "failed":
                    missing.append("illustration missing or revision differs")
                else:
                    verified.append(dict(picture, sha256=link["sha256"]))
            visible["illustrations"] = verified
        if "stated verdict differs from the method" in missing:
            visible["conclusion"] = "The stated result conflicts with the method check. Review the evidence."
        rows.append(dict(visible, id=ident, check=public, missing=missing))
        results.append(dict(id=ident, result=check["result"], missing=missing,
                            first_missing=missing[0] if missing else None, evidence_digest=digest(item),
                            **{k: check[k] for k in ("coverage", "need", "physical_validation", "information") if k in check}))
    safe = _projection({k:v for k,v in review.items() if k not in ("items","inventory")}, layers)
    for k in ("sources","history","templates"):
        safe[k] = [v for v in _list(safe.get(k)) if isinstance(v, dict) and not v.get("private")]
    if any("stated verdict differs from the method" in r["missing"] for r in results):
        safe.pop("conclusion", None)
    safe.update(inventory=[dict(id=k) for k in public_ids], items=rows)
    markdown, coverage = decision_report.compose(safe, rows)
    if len(public_ids) != len(inventory):
        coverage["withheld"] = len(inventory) - len(public_ids)
    gaps.extend(coverage["gaps"])
    gaps.extend("omitted item " + str(ident) for ident in coverage["omitted"])
    return markdown, dict(inventory=len(inventory), checked=len(results), decisions=results,
                          coverage=coverage, gaps=list(dict.fromkeys(gaps)), authority="NONE",
                          owner_acceptance=None)

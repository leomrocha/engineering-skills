"""Reconcile an independent requirements list with method evidence before rendering."""
from collections import defaultdict
from . import flags, reporting
from .state import digest

KINDS = {"measurement", "source-claim", "assumption", "calculation", "inference", "decision",
         "observation", "owner-decision", "counterevidence"}
ERRORS = (ValueError, KeyError, TypeError, ArithmeticError, AttributeError, OSError, IndexError)
WITHHELD = object()
UNAVAILABLE = "Some engineering review evidence is unavailable to the recipient"
FIELDS = {"illustrations": "images", "reasoning": "rationale", "proposition": "recommendation",
          "calculation": "calculations", "counterevidence": "competing_evidence", "keep_reason": "retain",
          "source": "sources", "exception_source": "sources", "unit": "units",
          "reference_frame": "frame_definition"}
JUDGMENT_FIELDS = {"software", "physical", "evidence", "sources", "counterevidence", "resolution",
                   "receipts", "delivery_scope", "method", "conditions", "revision", "procedure_id",
                   "procedure_revision", "quantity", "unit", "date", "limits", "calculation"}
DERIVED_FIELDS = {"reasoning", "conclusion", "verification", "alternatives", "proposition",
                  "keep_reason", "illustrations", "calculation", "need", "resolution", "verdict"}


def _text(x):
    return isinstance(x, str) and bool(x.strip()) and not reporting.PRIVATE_VALUE.search(x)


def _list(x):
    return x if isinstance(x, list) else []


def _show(key, value, context, layers):
    for field in {key, FIELDS.get(key, key)}:
        data = dict(context, **{field: value})
        if any(not reporting.project_fields(data, {field}, (rules,), set(), set()) for rules in layers):
            return False
    return True


def _project(value, context, layers, denied_sources, key=None, texts=True):
    if isinstance(value, dict):
        if value.get("private") or value.get("permitted", True) is not True:
            return WITHHELD
        if key in ("source", "scope_source") and value.get("id") in denied_sources:
            return WITHHELD
        local = {**context, **value}
        clean = {}
        for field, raw in value.items():
            if not isinstance(field, str) or texts and reporting.PRIVATE_VALUE.search(field):
                continue
            if raw is not None and not _show(field, raw, local, layers):
                continue
            child = _project(raw, local, layers, denied_sources, field, texts)
            if child is not WITHHELD:
                clean[field] = child
        if clean != value and key is not None:
            if any(k in value and value[k] != clean.get(k) for k in ("source", "sources", "scope_source")):
                return WITHHELD
            if any(k in value for k in ("text", "caption", "basis")):
                return WITHHELD
        return clean
    if isinstance(value, list):
        return [child for child in (_project(row, context, layers, denied_sources, key, texts) for row in value)
                if child is not WITHHELD]
    if isinstance(value, str) and (texts and (reporting.PRIVATE_VALUE.search(value)
                                              or reporting.ACCESS_VALUE.search(f"{key}: {value}"))
                                   or (key in ("source", "sources", "scope_source", "exception_source")
                                       and value in denied_sources)):
        return WITHHELD
    return value


def project_evidence(value, *, context=None, layers=(), denied_sources=(), texts=True):
    """Project nested evidence before use. A visible parent grants no child access.

    With texts=False, only a permission withholds a part: a mark such as `private`, a layer or a denied source. The words
    and the values of a text withhold nothing."""
    projected = _project(value, context or {}, layers, tuple(denied_sources), texts=texts)
    return None if projected is WITHHELD else projected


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


def _method(item, duty=None, sources=(), verified_executions=None):
    if item.get("method") == "event-delivery":
        return _delivery(item)
    if item.get("discipline") == "software":
        from .software_checks import check
        return check(item, verified_executions=verified_executions)
    elif item.get("physical") is not None:
        from .discipline_checks import check
        return check(item, duty=duty, sources=sources)
    else:
        return dict(result="UNKNOWN", gaps=["applicable method and criteria"])


def _objections(value):
    if isinstance(value, list):
        for row in value:
            yield from _objections(row)
    if not isinstance(value, dict):
        return
    if value.get("kind") == "counterevidence":
        yield value
    for field, child in value.items():
        if field in ("conflicts", "counterevidence", "competing_evidence") and child:
            yield from child if isinstance(child, list) else (child,)
        if field != "resolution":
            yield from _objections(child)


def _outside_scope(objection, duty, sources):
    """Retain the objection. A sourced, explicitly different scope does not dispute this duty."""
    if not isinstance(objection, dict) or not _text(objection.get("source")) or objection["source"] not in sources:
        return False
    scope = objection.get("scope")
    source_scope = sources[objection["source"]].get("scope")
    return isinstance(scope, dict) and scope == source_scope and any(
        key in duty and _text(scope.get(key)) and scope[key] != duty[key]
        for key in ("subject", "discipline", "quantity", "reference_frame", "procedure_revision"))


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
    from .discipline_checks import SCOPE_FIELDS
    physical = item.get("physical") is not None
    pinned = ("revision", "procedure_id", "procedure_revision", *SCOPE_FIELDS)
    for field in pinned:
        if field in duty and (field in item or not physical) and duty[field] != item.get(field):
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
        if (not isinstance(e, dict) or not _text(e.get("kind"))
                or e["kind"] not in KINDS or not _text(e.get("text"))):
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
    unsupported = bool(missing)
    if wrong:
        check = dict(result="UNKNOWN", gaps=["method scope"])
    else:
        try:
            allowed_sources = {*sources.keys(), *(source["locator"] for source in sources.values())}
            verified_executions = None
            if item.get("discipline") == "software" and item.get("method") != "event-delivery":
                from .software_checks import owner_execution_ids
                verified_executions = owner_execution_ids(project)
            check = _method(item, duty, allowed_sources, verified_executions)
        except ERRORS:
            check = dict(result="UNKNOWN", gaps=["unreadable method evidence"])
    missing.extend(check["gaps"])
    if not check["gaps"] and check["result"] not in ("PASS", "FAIL"):
        missing.append("conclusive method result")
    if item.get("verdict") and item["verdict"] != check["result"]:
        missing.append("stated verdict differs from the method")
    objections = list(_objections(item))
    if any(not _outside_scope(e, duty, sources) for e in objections):
        missing.append("resolution of contrary evidence")
        check["result"] = "CONFLICT"
    elif unsupported and check["result"] == "PASS":
        check["result"] = "UNKNOWN"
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
    if objections:
        check["objections"] = objections
    return check, list(dict.fromkeys(missing))


def _verified_pictures(pictures, project, missing):
    verified = []
    for picture in _list(pictures):
        if not isinstance(picture, dict) or picture.get("relevant") is not True:
            continue
        link = reporting.image_link(project, {k: picture[k] for k in ("path", "sha256") if k in picture})
        if link["state"] == "failed":
            missing.append("illustration missing or revision differs")
        else:
            verified.append(dict(picture, sha256=link["sha256"]))
    return verified


def _summary_check(check, item):
    public = {k: check[k] for k in ("result", "information", "validity", "gaps") if k in check}
    if "evidence" in item:
        if "coverage" in check:
            public["coverage"] = check["coverage"]
            public["checks"] = [{k: test[k] for k in ("ticket", "caller", "phase", "result", "test")}
                                for test in check["checks"]]
        if "comparisons" in check:
            public.update(comparisons=check["comparisons"], evidence=check["evidence"],
                          physical_validation=check["physical_validation"])
    return public


def assess(review, *, project=None, layers=()):
    from . import decision_report
    gaps, rows, results = [], [], []
    header = {k: v for k, v in review.items() if k not in ("items", "inventory")}
    safe = project_evidence(header, layers=layers)
    if safe is None:
        return "", dict(inventory=0, checked=0, decisions=[], coverage={}, gaps=[UNAVAILABLE],
                        authority="NONE", owner_acceptance=None)
    withheld = safe != header
    for field in ("subject", "intention", "audience", "purpose"):
        if not _text(safe.get(field)) and (field in safe or field not in header):
            gaps.append("review needs " + field)
    inventory = _index(review.get("inventory"), "inventory", gaps)
    items = _index(review.get("items"), "decision", gaps)
    refs = _index(safe.get("sources"), "bibliography", gaps)
    sources = {k: entries[0] for k, entries in refs.items() if len(entries) == 1 and
               all(_text(entries[0].get(x)) for x in ("name", "locator"))}
    denied = set()
    for source in _list(review.get("sources")):
        if isinstance(source, dict) and _text(source.get("id")):
            rendered = refs.get(source["id"], [])
            if not any(row.get("locator") == source.get("locator") for row in rendered):
                denied.update(source[k] for k in ("id", "name", "locator") if _text(source.get(k)))
    if denied:
        safe = project_evidence(safe, layers=layers, denied_sources=denied)
    if not inventory:
        gaps.append("independent requirement inventory")
    public_ids = []
    for ident in dict.fromkeys([*inventory, *items]):
        expected, actual = inventory.get(ident, []), items.get(ident, [])
        projected = [project_evidence(record, context=header, layers=layers, denied_sources=denied)
                     for record in expected + actual]
        if any(record is None or not _text(record.get("id")) or not _text(record.get("subject"))
               for record in projected):
            withheld = True
            continue
        duty = projected[0] if expected else {}
        item = projected[len(expected)] if actual else duty
        raw_duty = expected[0] if expected else {}
        raw_item = actual[0] if actual else raw_duty
        restricted = duty != raw_duty or item != raw_item
        withheld |= restricted
        restricted_judgment = duty != raw_duty or any(item.get(k) != raw_item.get(k) for k in JUDGMENT_FIELDS)
        if "date" in header and safe.get("date") != header.get("date"):
            restricted_judgment = True
        missing = []
        if not expected:
            missing.append("unlisted decision")
        if not actual:
            missing.append("missing decision")
        if len(expected) > 1 or len(actual) > 1:
            missing.append("ambiguous identifier")
        if expected:
            public_ids.append(ident)
        if "date" in safe:
            if "date" in item and item["date"] != safe["date"]:
                missing.append("question date differs")
            item = dict(item, date=safe["date"])
        if restricted_judgment:
            missing.append("applicable evidence unavailable to the recipient")
        if missing:
            check = dict(result="UNKNOWN", gaps=missing)
        else:
            try:
                check, missing = _check(item, duty, sources, project)
            except ERRORS:
                missing = ["unreadable decision evidence"]
                check = dict(result="UNKNOWN", gaps=missing)
        excluded = {"software", "physical", "need", "check", "missing", "private"}
        visible = {k: v for k, v in item.items() if k not in excluded}
        if restricted:
            for key in DERIVED_FIELDS:
                # The submitted prose lacks provenance for individual words.
                visible.pop(key, None)
            if restricted_judgment:
                for key in ("evidence", "counterevidence", "receipts"):
                    visible.pop(key, None)
        if project is not None and visible.get("illustrations"):
            visible["illustrations"] = _verified_pictures(visible["illustrations"], project, missing)
        if "stated verdict differs from the method" in missing:
            visible["conclusion"] = "The stated result conflicts with the method check. Review the evidence."
        elif check["result"] not in ("PASS", "FAIL"):
            visible.pop("conclusion", None)
        if "objections" in check and "evidence" in visible:
            visible["counterevidence"] = check["objections"]
        summary = flags.flags(check["result"], missing)
        if missing or "information" not in check:
            check["information"] = summary["information"]
        check.setdefault("validity", summary["validity"])
        public = _summary_check(check, visible)
        rows.append(dict(visible, id=ident, check=public, missing=missing))
        decision = dict(id=ident, result=check["result"], missing=missing,
                        first_missing=missing[0] if missing else None)
        decision.update({k: public[k] for k in ("coverage", "physical_validation", "information", "validity") if k in public})
        if not restricted:
            decision["evidence_digest"] = digest(item)
            if "need" in check:
                need = project_evidence(check["need"], context=item, layers=layers, denied_sources=denied)
                if need == check["need"]:
                    decision["need"] = need
        results.append(decision)
    if withheld or any(r["result"] not in ("PASS", "FAIL") for r in results):
        safe.pop("conclusion", None)
    if withheld:
        gaps.append(UNAVAILABLE)
    safe.update(inventory=[dict(id=k) for k in public_ids], items=rows)
    markdown, coverage = decision_report.compose(safe, rows)
    gaps.extend(coverage["gaps"])
    gaps.extend("omitted item " + str(ident) for ident in coverage["omitted"])
    return markdown, dict(inventory=len(public_ids), checked=len(results), decisions=results,
                          coverage=coverage, gaps=list(dict.fromkeys(gaps)), authority="NONE",
                          owner_acceptance=None)

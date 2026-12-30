"""Records of work that an agent did outside the launcher.

A record is REPORTED: the launcher ran nothing and compared nothing. It never enters `state["jobs"]`, so no function that
reuses, resumes or checks a task reads it. The journal keeps each revision as the writer gave it.
"""

from collections import Counter
import os
import re
import time

from .checks import check_warning
from .state import ACCESS_VALUE, digest, encode, require, text

STATUS = "REPORTED"
PREFIX = "reported:"
REASON = "REPORTED work; no check of the launcher confirms it"
# Each field of a record with the part of the replies that an absent value affects.
FIELDS = {
    "object": "the recall cannot find the record from the words of a request",
    "goal": "the aim of the work",
    "kind": "the kind of the work",
    "files": "the files that the work changed",
    "result": "the outcome of the work",
    "checks": "the checks of the work",
    "failures": "the failure causes of the work",
    "decisions": "the decisions of the work",
    "counterexamples": "the counterexamples of the work",
    "open_points": "the open points of the work",
    "sources": "the sources of the work",
    "commit": "the revision that holds the work",
    "date": "the date of the work",
    "continues": "the link with an earlier task",
}
# Fields that a writer adds only when they apply. An absent one is no gap.
OPTIONAL = {
    "discipline": "the engineering discipline of the decision",
    "protocol": "the applicable procedure",
    "protocol_revision": "the applicable procedure revision",
    "duties": "the checks that the decision needs",
    "observations": "evidence of each check",
    "replaces": "the mark of the replaced result in the recall",
    "steps": "the proposal of a script or a procedure from repeated work",
}
SAME_CAUSE = "same_cause_as"
READ = {**FIELDS, **OPTIONAL}
TEXTS = ("object", "goal", "kind", "commit", "date", "continues")
LISTS = ("files", "open_points", "sources")
CHECKS = {
    "passed": "the checks that ran and passed",
    "failed": "the checks that ran and failed",
    "not_run": "the checks that did not run",
}
# The fields of one list item. A text in place of an item is the first field.
PARTS = {
    "failures": ("failure", "cause", "correction", "code", "time"),
    "decisions": ("decision", "reason", "alternatives"),
    "counterexamples": ("reason", "input", "expected"),
}
ANY_VALUE = {"alternatives", "input", "expected"}
# A path in a text that names a place out of the project. A route such as /api/orders has the same form, so the folders are named.
OUTSIDE = re.compile(r"(?i)(?<![a-z0-9_./})])(?<!/\*)(?<!/\*\*)/(?:Applications|Library|Volumes|cygdrive|data|media|net|opt|run|srv|usr|workspaces?)/"
                     r"|(?<![a-z0-9_.])\.\.[/\\]|(?<![a-z0-9_/])~(?:[a-z_][\w.-]{2,})?[/\\]|(?<![a-z0-9])[a-z]:[/\\]|(?<!\\)\\\\[\w.-]+\\")
# Lists and objects inside each other that a reply gives below the third level of a field. `eng_sk status` gives every level.
DEPTH = 200


def owned(store, row):
    """A record belongs to the caller: same project, user and session."""
    return (row.get("project"), row.get("actor"), row.get("session")) == (store.key, store.actor, store.session)


def private(value, private_text):
    """True for a text of a record that no recall shows: it holds a path out of the project or a protected word."""
    return bool(private_text.search(value) or ACCESS_VALUE.search(value) or OUTSIDE.search(value))


def outside(value):
    """True for a path out of the project."""
    return value.startswith(("~", "\\")) or os.path.isabs(value) or ".." in re.split(r"[/\\]", value)


def record_id(value, private_text):
    """Return the complete ID of a record from the name that the writer gives."""
    try:
        name = text(value, strict=True).removeprefix(PREFIX)
        text(name, strict=True)
    except ValueError:
        raise ValueError("invalid record ID: expected a text without control characters") from None
    # TODO: the code after this check must handle the missing value
    check_warning(not (private(name, private_text) or outside(name)),
                  "invalid record ID: it holds a path out of the project or a protected word")
    return PREFIX + name


def entries(state):
    found = state.get("reported_work", {})
    require(type(found) is dict, "malformed map of the reported work")
    return found


def check_entry(entry):
    """Refuse a stored record that a reader cannot use."""
    rows = entry.get("revisions") if type(entry) is dict else None
    require(type(rows) is list and rows and all(
        type(row) is dict and row.get("revision") == number and type(row.get("given")) is dict
        and type(row.get("recorded_at")) in (int, float) for number, row in enumerate(rows, 1))
        and all(type(entry.get(key)) is str for key in ("project", "actor")) and isinstance(entry.get("session"), (str, type(None))),
        "malformed reported record")
    encode(entry)
    return entry


def present(entry):
    """Join the revisions: a later field replaces the earlier one, an absent field keeps it and null empties it."""
    joined = {}
    for row in entry["revisions"]:
        joined.update(row["given"])
    return {key: value for key, value in joined.items() if value is not None}


def parts(given, name):
    """Return the readable items of one list as pairs of their position and an object."""
    first, rows = PARTS[name][0], given.get(name)
    items = [(place, {first: item} if type(item) is str else item) for place, item in enumerate(rows if type(rows) is list else ())]
    return [(place, item) for place, item in items if type(item) is dict]


UNKNOWN_TASK = "no other task of this project, user and session has this ID"


def readable(value):
    """Return the text of a field, or None."""
    return value.strip() if type(value) is str and value.strip() else None


def _gap(field, affects, reason=None, ident=None):
    return dict(field=field, affects=affects, **({"reason": reason} if reason else {}), **({"id": ident} if ident else {}))


def _text_gap(field, affects, value):
    if value is None:
        return [_gap(field, affects)]
    return [] if readable(value) else [_gap(field, affects, "the value holds no text")]


def replaced_names(given):
    """Return each usable name in the field `replaces`: one ID or a list of IDs."""
    value = given.get("replaces")
    return [name for item in (value if type(value) is list else [value]) if (name := readable(item))]


def work_steps(given):
    """Return the steps as pairs of their kind, `run` for a command and `text` for other work, and their words.

    None: the record holds no list of steps, or one item has no usable form. Then no program compares the steps.
    """
    rows, found = given.get("steps"), []
    for item in rows if type(rows) is list else ():
        name, value = ("run", readable(item.get("run"))) if type(item) is dict else ("text", readable(item))
        if value is None:
            return None
        found.append((name, value))
    return found or None


def _optional_gaps(given, known):
    """Name each value of an optional field that has no effect."""
    affects, found = OPTIONAL["replaces"], []
    for key in ("discipline", "protocol", "protocol_revision"):
        if key in given:
            found.extend(_text_gap(key, OPTIONAL[key], given[key]))
    for key in ("duties", "observations"):
        if key in given and type(given[key]) is not dict:
            found.append(_gap(key, OPTIONAL[key], "expected an object keyed by duty ID"))
    for row in duty_checks(given):
        if row["finding"] in ("missing observation", "invalid duty", "missing evidence", "unmatched observation"):
            found.append(_gap(row["field"], OPTIONAL["duties"], row["finding"]))
    value = given.get("replaces")
    for place, item in enumerate(value if type(value) is list else [] if value is None else [value]):
        label = f"replaces[{place}]" if type(value) is list else "replaces"
        if readable(item) is None:
            found.append(_gap(label, affects, "the value holds no ID"))
        elif not known(name := readable(item)):
            found.append(_gap(label, affects, UNKNOWN_TASK, name))
    affects, steps = OPTIONAL["steps"], given.get("steps")
    if steps is not None and type(steps) is not list:
        found.append(_gap("steps", affects, "the value is no list"))
    for place, item in enumerate(steps if type(steps) is list else ()):
        if work_steps({"steps": [item]}) is None:
            found.append(_gap(f"steps[{place}]", affects, "the item is no text and no object with a command in run"))
    for place, item in parts(given, "failures"):
        if (link := item.get(SAME_CAUSE)) is not None:
            label, affects = f"failures[{place}].{SAME_CAUSE}", "the group of equal causes"
            if (name := readable(link)) is None:
                found.append(_gap(label, affects, "the value holds no ID"))
            elif not known(name):
                found.append(_gap(label, affects, UNKNOWN_TASK, name))
    return found


def discrepancy(seen):
    """Localize the first observed break. Each stage needs explicit evidence about the previous stage."""
    if seen.get("available") is False:
        return "resource unavailable"
    if seen.get("inventory_match") is False:
        if seen.get("coverage") == "complete" and readable(seen.get("inventory_revision")):
            return "absent from stated inventory"
        return "inventory coverage unresolved"
    if seen.get("inventory_match") is True and seen.get("retrieved") is False:
        return "retrieval missed existing resource"
    if seen.get("retrieved") is True and seen.get("used") is False:
        return "resource not used"
    if seen.get("executed") is True and seen.get("delivered") is False:
        return "missing handoff"
    return "review discrepancy"


def duty_checks(given):
    """Compare explicit duties with reported observations. A discrepancy never proves a cause."""
    duties, observations = (given.get(key) if type(given.get(key)) is dict else {}
                            for key in ("duties", "observations"))
    for index, key in enumerate(dict.fromkeys((*duties, *observations))):
        duty, seen = duties.get(key), observations.get(key)
        seen = seen if type(seen) is dict else {}
        status = readable(seen.get("status"))
        if key not in duties:
            finding = "unmatched observation"
        elif not readable(key) or type(duty) is not dict or not readable(duty.get("requires")):
            finding = "invalid duty"
        elif not status:
            finding = "missing observation"
        elif not readable(seen.get("evidence")):
            finding = "missing evidence"
        elif duty.get("revision") is not None and duty["revision"] != seen.get("revision"):
            finding = "revision differs"
        elif status in ("wait", "excluded", "refused"):
            finding = "awaiting condition" if status == "wait" else "review applicability"
        elif status != "observed" or any(seen.get(key) is False for key in
                                        ("available", "inventory_match", "retrieved", "used", "executed", "delivered")):
            finding = discrepancy(seen)
        elif "expected" in duty and ("actual" not in seen or seen["actual"] is None):
            finding = "missing observation"
        elif "expected" in duty and (duty["expected"] is None or encode(duty["expected"]) != encode(seen["actual"])):
            finding = "result differs"
        elif any(k in duty and duty[k] != seen.get(k) for k in ("quantity", "subject", "conditions", "frame")):
            finding = "scope differs"
        elif duty.get("unit") is not None and duty["unit"] != seen.get("unit"):
            finding = "unit differs"
        else:
            finding = "evidence reported"
        yield dict(field=f"duties[{index}]", finding=finding)


def missing(given, known=lambda name: True):
    """Name each absent field and each value that a reader cannot use. `known` tells that a task ID names an earlier task."""
    found = []
    for name, affects in FIELDS.items():
        value = given.get(name)
        if name in TEXTS:
            found += _text_gap(name, affects, value)
            if name == "continues" and (link := readable(value)) and not known(link):
                found.append(_gap(name, affects, UNKNOWN_TASK, link))
        elif value is None:
            found.append(_gap(name, affects))
        elif name in LISTS and type(value) is not list or name in PARTS and type(value) is not list:
            found.append(_gap(name, affects, "the value is no list"))
        elif name == "files":
            found += [row for place, item in enumerate(value) for row in _text_gap(f"files[{place}]", affects, item)]
        elif name == "checks":
            if type(value) is not dict:
                found.append(_gap(name, affects, "the value is no object with passed, failed and not_run"))
                continue
            for key, part in CHECKS.items():
                if type(value.get(key)) is not list:
                    found.append(_gap(f"checks.{key}", part, None if value.get(key) is None else "the value is no list"))
        elif name in PARTS:
            items = dict(parts(given, name))
            for place in range(len(value)):
                label = f"{name}[{place}]"
                if place not in items:
                    found.append(_gap(label, affects, "the item is no text and no object"))
                    continue
                for key in PARTS[name]:
                    held, part = items[place].get(key), f"the field {key} of item {place + 1} of {name}"
                    if key not in ANY_VALUE:
                        found += _text_gap(f"{label}.{key}", part, held)
                    elif held is None:
                        found.append(_gap(f"{label}.{key}", part))
    return found + _optional_gaps(given, known)


def unknown_fields(given):
    """Name each field of the writer that no reader uses. The record keeps its value."""
    found = [name for name in given if name not in READ]
    if type(given.get("checks")) is dict:
        found += [f"checks.{name}" for name in given["checks"] if name not in CHECKS]
    return found + [f"{name}[{place}].{key}" for name in PARTS for place, item in parts(given, name)
                    for key in item if key not in PARTS[name] and not (name == "failures" and key in (SAME_CAUSE, "scope"))]


def earlier_task(store, state, ident, name):
    """Return the ID of the task that `name` continues, or None. The prefix of a record can be absent."""
    for kind, key in (("jobs", name), ("reported_work", name), ("reported_work", PREFIX + name)):
        rows = state.get(kind, {})
        row = rows.get(key) if type(rows) is dict else None
        if key != ident and type(row) is dict and owned(store, {"project": store.key, "actor": store.actor, **row}):
            return key
    return None


def gaps(store, state, ident, given, circles=None):
    """Return the gaps of one record. `circles` holds the result of `link_circles` for a reader of many records."""
    found = missing(given, lambda name: earlier_task(store, state, ident, name) is not None)
    if replaced_names(given) and (circle := (link_circles(replacement_links(store, state, ident)) if circles is None else circles).get(ident)):
        found.append(_gap("replaces", OPTIONAL["replaces"], circle_reason(circle)))
    return found


def replaced_tasks(store, state, ident):
    """Return the ID of each task that a record of the caller replaces. A defective record replaces none."""
    rows = state.get("reported_work")
    entry = rows.get(ident) if type(rows) is dict else None
    try:
        if entry is None or not owned(store, check_entry(entry)):
            return []
        names = replaced_names(present(entry))
    except (ValueError, TypeError, RecursionError):
        return []    # The reader of the journal names the defect.
    return list(dict.fromkeys(key for name in names if (key := earlier_task(store, state, ident, name))))


def replacement_links(store, state, start=None):
    """Return the tasks that each record of the caller replaces. A record that replaces none has no entry.

    With `start`, the reply holds only the links that the record `start` reaches.
    """
    rows = state.get("reported_work")
    if start is None:
        return {ident: found for ident in (rows if type(rows) is dict else ()) if (found := replaced_tasks(store, state, ident))}
    links, waiting = {}, [start]
    while waiting:
        if (ident := waiting.pop()) not in links and (found := replaced_tasks(store, state, ident)):
            links[ident] = found
            waiting += found
    return links


def link_circles(links):
    """Return the circle of each record that stands in one: the records that replace each other, in the order of their IDs.

    A record names no replacement of itself. The search visits each record and each link two times, also in a long chain.
    """
    ended, seen, back = [], set(), {}
    for start in links:
        if start in seen:
            continue
        seen.add(start)
        path = [(start, iter(links[start]))]
        while path:
            name, others = path[-1]
            for other in others:
                back.setdefault(other, []).append(name)
                if other not in seen:
                    seen.add(other)
                    path.append((other, iter(links.get(other, ()))))
                    break
            else:
                ended.append(name)
                path.pop()
    circles, placed = {}, set()
    for start in reversed(ended):
        if start in placed:
            continue
        placed.add(start)
        group, waiting = [start], [start]
        while waiting:
            for name in back.get(waiting.pop(), ()):
                if name not in placed:
                    placed.add(name)
                    group.append(name)
                    waiting.append(name)
        if len(group) > 1:
            circles.update(dict.fromkeys(group, sorted(group)))
    return circles


def circle_reason(circle):
    return f"the records {', '.join(circle)} replace each other in a circle, so none of them gets a mark for this circle"


def replacements(store, state):
    """Return the later records of each replaced task by its ID, and each circle of records that replace each other.

    Only the writer of a record states a replacement: no program compares the two results.
    """
    links, marks = replacement_links(store, state), {}
    member = link_circles(links)
    for ident, names in links.items():
        for name in names:
            if ident not in member or member.get(name) is not member[ident]:
                marks.setdefault(name, []).append(dict(task=ident, revision=len(state["reported_work"][ident]["revisions"]), status=STATUS))
    return marks, list({circle[0]: circle for ident in links if (circle := member.get(ident))}.values())


def event_key(store, ident, revision):
    return digest([store.key, store.session, ident, revision])


def failure_items(given):
    """Match repeated submissions by symptom and cause, independently of corrections and timestamps."""
    found = Counter()
    for _, item in parts(given, "failures"):
        fields = tuple(readable(item.get(field)) for field in ("failure", "cause", "code"))
        if any(fields):
            found[fields] += 1
    return found


def record(store, value, *, private_text, allowed, command):
    """Store one reported record or one more revision of it. Absent information refuses nothing."""
    require(type(value) is dict, "supply one JSON object")
    try:
        encode(value)
    except (RecursionError, ValueError):
        raise ValueError("the object holds a text, a number or a depth that JSON does not permit") from None
    given = {key: item for key, item in value.items() if key not in ("id", "corrects")}
    corrects, named = value.get("corrects"), value.get("id") is not None
    ident = (record_id(value["id"], private_text) if named else
             PREFIX + digest([store.key, store.actor, store.session, given])[:24])
    with store.transaction() as state:
        allowed(state)
        rows = entries(state)
        entry, later = rows.get(ident), []
        if entry is None:
            entry = dict(project=store.key, actor=store.actor, session=store.session, revisions=[])
            outcome = "RECORDED"
        else:
            check_entry(entry)
            require(owned(store, entry), "the record ID belongs to another session, project or user")
            # Without an ID, an equal content is a repeated call. It cancels no later correction.
            same = not named or digest(present(entry)) == digest(present({"revisions": [*entry["revisions"], {"given": given}]}))
            outcome = "UNCHANGED" if same else "CORRECTED"
        prior = failure_items(present(entry)) if "failures" in given else Counter()
        last = len(entry["revisions"])
        valid = type(corrects) is int and 0 < corrects <= last
        if outcome != "UNCHANGED":
            if valid:
                later = list(range(corrects + 1, last + 1))
            entry["revisions"].append(dict(revision=last + 1, recorded_at=time.time(), given=given, corrects=corrects))
            rows[ident] = entry
        found = present(entry)
        absent = gaps(store, state, ident, found)
        if corrects is not None and not valid:
            absent.append(_gap("corrects", "the order of the corrections", "the record had no revision with this number"))
        if name := withheld_object(found, private_text):
            absent.append(_gap("object", FIELDS["object"], name))
        result = dict(status=STATUS, id=ident, revision=len(entry["revisions"]), state=outcome, missing=absent,
                    unknown_fields=unknown_fields(found), **({"later_revisions": later} if later else {}),
                    authority="NONE", read=command(ident))
        warnings = []
        if outcome != "UNCHANGED":
            for check in duty_checks(found):
                if check["finding"] in ("scope differs", "revision differs", "result differs", "unit differs"):
                    field = check["field"]
                    key = list(found["duties"])[int(field[7:-1])]
                    marker = digest([store.key, store.actor, store.session, ident, key,
                                     found["duties"][key], found["observations"][key]])
                    previous = state.setdefault("duty_notices", {})
                    if marker not in previous:
                        previous[marker] = result["revision"]
                        warnings.append(dict(id=marker, duty=field, discrepancy=check["finding"],
                                             evidence=event_key(store, ident, result["revision"]),
                                             consequence="withhold dependent conclusion",
                                             next_action="compare the duty and observation in this revision",
                                             expires="when the duty or evidence changes"))
        if warnings:
            result["notices"] = warnings
    # Emit only committed revisions. The capture keeps no raw identifier or failure text.
    from . import incidents
    if outcome != "UNCHANGED" and incidents.enabled(store):
        incidents.emit(store, "work.reported", event_id=event_key(store, ident, result["revision"]),
                       revision=result["revision"], failures=sum((failure_items(given) - prior).values()), status=STATUS)
    return result


def withheld_object(given, private_text):
    """Return the reason why no recall shows the object of a record, or None. A protected word alone, such as token, is a name."""
    name = given.get("object")
    if type(name) is str and (ACCESS_VALUE.search(name) or OUTSIDE.search(name) or any(
            re.search(r"[/\\:]", match[0]) for match in private_text.finditer(name))):
        return "the text holds a path out of the project or an access value, so no recall shows it"
    return None


def view(store, state, ident, entry, private_text, circles=None):
    """Return the record in the form of a task, for the readers of the recall only. `circles`: see `gaps`."""
    check_entry(entry)
    given = present(entry)
    earlier = earlier_task(store, state, ident, link) if (link := readable(given.get("continues"))) else None
    name = None if withheld_object(given, private_text) else readable(given.get("object")) and given["object"]
    return dict(
        request_id=ident, status=STATUS, operation=None, **{key: entry[key] for key in ("project", "actor", "session")},
        request={"conditions": {"object": name}, **({"recheck": {"previous_request_id": earlier}} if earlier else {})},
        failed_attempts=[dict(status=STATUS, gap=item.get("cause"), failure_code=item.get("code"), correction=item.get("correction"),
                              failure=item.get("failure"), **({SAME_CAUSE: link} if (link := readable(item.get(SAME_CAUSE))) else {})) for _, item in parts(given, "failures")],
        reported=given, missing=gaps(store, state, ident, given, circles), entry=entry, revision=len(entry["revisions"]),
        recorded_at=entry["revisions"][-1]["recorded_at"])


def is_view(job):
    """True for a task that `view` made from a record. No status of a launcher task makes one."""
    return "entry" in job and job.get("status") == STATUS


def status(store, state, ident, command, *, stored=False):
    """Give the owner the present record with each text, or each stored revision."""
    entry = check_entry(entries(state)[ident])
    require(owned(store, entry), "different session, project or state owner")
    if stored:
        return dict(status="FOUND", id=ident, records=[dict(kind="reported-work", record=entry)])
    given, last = present(entry), entry["revisions"][-1]
    return dict(status=STATUS, id=ident, revision=last["revision"], recorded_at=last["recorded_at"],
                **{name: given[name] for name in READ if name in given}, missing=gaps(store, state, ident, given),
                unknown_fields=unknown_fields(given), authority="NONE", reason=REASON, read=command(ident))


def deep(value):
    """True when a value holds more than DEPTH lists and objects inside each other."""
    level = [value] if type(value) in (list, dict) else []
    for _ in range(DEPTH):
        level = [part for item in level for part in (item.values() if type(item) is dict else item) if type(part) in (list, dict)]
    return bool(level)


def readable_parts(given, private_text):
    """Return the known fields without each value that stays in the journal, the names of the fields with a withheld text and
    the names of the fields that are too deep for a reply."""
    withheld, nested = [], []

    def keep(value, field, name=None, level=0):
        """Return a list with the value, or an empty list when the value stays in the journal."""
        if level == 3 and deep(value):
            nested.append(field)
            return []
        if type(value) is str:
            # The name of a field and its value can give an access value together.
            hidden = private(value, private_text) or name is not None and private(f"{name}={value}", private_text)
            hidden = hidden or field.startswith(("files[", "sources[")) and outside(value)
            if hidden:
                withheld.append(field)
            return [] if hidden else [value]
        if type(value) is list:
            return [[row for place, item in enumerate(value) for row in keep(item, f"{field}[{place}]", level=level + 1)]]
        if type(value) is dict:
            found = {}
            for key, item in value.items():
                if private(key, private_text):
                    withheld.append(f"{field}, the name of one field")
                elif kept := keep(item, f"{field}.{key}", key, level + 1):
                    found[key] = kept[0]
            return [found]
        return [value]

    shown = {name: kept[0] for name in READ if name in given and name != "object" and (kept := keep(given[name], name))}
    return shown, withheld, nested


def result_text(given, private_text):
    """Return the result as one text, or None when it is absent or a part of it stays in the journal."""
    shown, withheld, nested = readable_parts({"result": given.get("result")}, private_text)
    result = None if withheld or nested else shown["result"]
    return result if type(result) is str or result is None else encode(result).decode()

"""Records of work that an agent did outside the launcher.

A record is REPORTED: the launcher ran nothing and compared nothing. It never enters `state["jobs"]`, so no function that
reuses, resumes or checks a task reads it. The journal keeps each revision as the writer gave it.
"""

import os
import re
import time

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
    require(not (private(name, private_text) or outside(name)),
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


def readable(value):
    """Return the text of a field, or None."""
    return value.strip() if type(value) is str and value.strip() else None


def _gap(field, affects, reason=None, ident=None):
    return dict(field=field, affects=affects, **({"reason": reason} if reason else {}), **({"id": ident} if ident else {}))


def _text_gap(field, affects, value):
    if value is None:
        return [_gap(field, affects)]
    return [] if readable(value) else [_gap(field, affects, "the value holds no text")]


def missing(given, known=lambda name: True):
    """Name each absent field and each value that a reader cannot use. `known` tells that a task ID names an earlier task."""
    found = []
    for name, affects in FIELDS.items():
        value = given.get(name)
        if name in TEXTS:
            found += _text_gap(name, affects, value)
            if name == "continues" and readable(value) and not known(value):
                found.append(_gap(name, affects, "no other task of this project, user and session has this ID", value))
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
    return found


def unknown_fields(given):
    """Name each field of the writer that no reader uses. The record keeps its value."""
    found = [name for name in given if name not in FIELDS]
    if type(given.get("checks")) is dict:
        found += [f"checks.{name}" for name in given["checks"] if name not in CHECKS]
    return found + [f"{name}[{place}].{key}" for name in PARTS for place, item in parts(given, name)
                    for key in item if key not in PARTS[name]]


def earlier_task(store, state, ident, name):
    """Return the ID of the task that `name` continues, or None. The prefix of a record can be absent."""
    for kind, key in (("jobs", name), ("reported_work", name), ("reported_work", PREFIX + name)):
        rows = state.get(kind, {})
        row = rows.get(key) if type(rows) is dict else None
        if key != ident and type(row) is dict and owned(store, {"project": store.key, "actor": store.actor, **row}):
            return key
    return None


def gaps(store, state, ident, given):
    return missing(given, lambda name: earlier_task(store, state, ident, name) is not None)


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
        return dict(status=STATUS, id=ident, revision=len(entry["revisions"]), state=outcome, missing=absent,
                    unknown_fields=unknown_fields(found), **({"later_revisions": later} if later else {}),
                    authority="NONE", read=command(ident))


def withheld_object(given, private_text):
    """Return the reason why no recall shows the object of a record, or None. A protected word alone, such as token, is a name."""
    name = given.get("object")
    if type(name) is str and (ACCESS_VALUE.search(name) or OUTSIDE.search(name) or any(
            re.search(r"[/\\:]", match[0]) for match in private_text.finditer(name))):
        return "the text holds a path out of the project or an access value, so no recall shows it"
    return None


def view(store, state, ident, entry, private_text):
    """Return the record in the form of a task, for the readers of the recall only."""
    check_entry(entry)
    given = present(entry)
    earlier = earlier_task(store, state, ident, given["continues"]) if readable(given.get("continues")) else None
    name = None if withheld_object(given, private_text) else readable(given.get("object")) and given["object"]
    return dict(
        request_id=ident, status=STATUS, operation=None, **{key: entry[key] for key in ("project", "actor", "session")},
        request={"conditions": {"object": name}, **({"recheck": {"previous_request_id": earlier}} if earlier else {})},
        failed_attempts=[dict(status=STATUS, gap=item.get("cause"), failure_code=item.get("code"), correction=item.get("correction"),
                              failure=item.get("failure")) for _, item in parts(given, "failures")],
        reported=given, missing=gaps(store, state, ident, given), entry=entry, revision=len(entry["revisions"]),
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
                **{name: given[name] for name in FIELDS if name in given}, missing=gaps(store, state, ident, given),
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

    shown = {name: kept[0] for name in FIELDS if name in given and name != "object" and (kept := keep(given[name], name))}
    return shown, withheld, nested


def result_text(given, private_text):
    """Return the result as one text, or None when it is absent or a part of it stays in the journal."""
    shown, withheld, nested = readable_parts({"result": given.get("result")}, private_text)
    result = None if withheld or nested else shown["result"]
    return result if type(result) is str or result is None else encode(result).decode()

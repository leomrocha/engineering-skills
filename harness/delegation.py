"""Prepare a part of a request for another agent, and check the return of that agent. No function writes or starts work."""

import os
from pathlib import PurePosixPath
import re

from .flags import flags
from .operations import BASE_OBLIGATIONS, project_file, recall_page, request_parts, request_work, shortened
from .policy import resolve
from .requests import PERMISSIONS, condition_obligations, names_action, obligation_rows, permission_state
from .state import FUNCTION_WORDS, digest, object_terms, require, text

VERSION = 1
SHA256 = re.compile("[0-9a-f]{64}")
RETURNS = dict(
    assignment_digest="The field `digest` of this assignment.",
    read="One entry for each path of `instructions` and `inputs`: the path and the SHA-256 that you compute from the bytes that you read.",
    obligations="One row for each item of `work.obligations`: `id`, `state` (`used` or `could_not_apply`), `evidence` (a list of "
                "`path` and `sha256` of project files that show the use) and `reason`.",
    written="The project-relative path of each file that you wrote. Give an empty list when you wrote none.",
    retained="Each text that you keep in memory after the work. Give an empty list when you keep none.",
)
SCOPE = ("The check compares the named files, digests and evidence with the assignment. It does not prove that the work is correct. "
         "It finds no write and no kept text that the receiver does not name, except a changed file of the receipt.")
# Words that name no object of a restriction: "any file" concerns each file.
_GENERAL = {"anything", "nothing", "something", "everything", "file", "files", "fichier", "fichiers", "aucun", "aucune", "rien", "content",
            "contents", "without", "sans", "unchanged", "untouched", "leave", "keep", "no", "never", "avoid", "must"}


def _fields(value, required, optional, name):
    require(type(value) is dict and set(required) <= value.keys() and value.keys() <= {*required, *optional},
            f"{name}: expected the fields {', '.join(required)}" + (f" and optional {', '.join(optional)}" if optional else ""))
    return value


def _paths(value, name):
    require(type(value) is list and all(type(item) is str and item.strip() for item in value), f"{name}: expected a list of paths")
    return list(dict.fromkeys(value))


def _clean(name):
    """Return the project-relative form of a path, or None for a path out of the project."""
    path = PurePosixPath(name)
    return None if path.is_absolute() or ".." in path.parts or not path.parts or "\0" in name else str(path)


def _file_digest(store, name):
    """Return the SHA-256 of a direct project file, or None for an absent file, a link and a path out of the project."""
    try:
        return digest(project_file(store, name).read_bytes())
    except (OSError, RuntimeError, ValueError):
        return None


def _words(value):
    return {term.text for term in object_terms(value)} - FUNCTION_WORDS - _GENERAL


def _refused_object(refused, asked):
    """Return the first refused text whose object the other text names. The verb of a restriction names no object."""
    for limit in refused:
        named = {word for word in _words(limit) if not names_action(word)}
        if named and named <= _words(asked):
            return limit
    return None


def _refused_file(refused, name):
    """Return the refused text that names a file by its path, its name or its name without the extension."""
    path = PurePosixPath(name)
    names = {str(path), path.name, *([path.stem] if len(path.stem) > 2 else [])}
    return next((limit for limit in refused if any(
        re.search(r"(?<![\w-])" + re.escape(item) + r"(?![\w-])", limit, re.I) for item in names)), None)


def _permissions(asked, task):
    """Join the permissions of the request and of the task. No state is wider than the state of the request."""
    joined, conflicts = {}, []
    for name in PERMISSIONS:
        owner, part = asked["permissions"][name], task["permissions"][name]
        refused = list(dict.fromkeys([*owner["refused"], *part["refused"]]))
        joined[name] = dict(state="refused" if "refused" in (owner["state"], part["state"]) else
                            permission_state(owner["requested"], refused), requested=owner["requested"], refused=refused)
        wants = part["requested"]
        if name == "edit" and not wants and "execution" in task["kinds"] and "execution" not in asked["kinds"]:
            wants = task["execution"]
        limit = _refused_object(owner["refused"], ". ".join(wants)) if owner["state"] == "limited" and wants else None
        if wants and (owner["state"] == "refused" or limit or owner["state"] == "not_stated" and name in ("edit", "memory")):
            conflicts.append(dict(permission=name, request_state=owner["state"], task=". ".join(wants), **({"refused": limit} if limit else {})))
    return joined, conflicts


def delegate(store, value):
    """Return the assignment for the receiver and the receipt for the caller. The digests of the files stay in the receipt."""
    _fields(value, ("request", "task"), ("inputs", "outputs"), "delegate")
    request, task = text(value["request"]), text(value["task"])
    inputs, outputs = (_paths(value.get(name, []), name) for name in ("inputs", "outputs"))
    state = store.snapshot()
    context = recall_page(store, state, request)["context"]
    asked, part = request_work(request), request_work(task)
    part["execution"] = [task] if "execution" in part["kinds"] else []
    permissions, conflicts = _permissions(asked, part)
    gaps = [dict(row, **{"from": "request"}) for row in context["gaps"]]
    if not part["kinds"]:
        gaps.append({"field": "work.kinds", "reason": "the English and French words of the task name no kind of work; read the task",
                     "from": "task"})
    for name in ("cancellation", "advice", "audit"):
        if part["permissions"][name]["state"] == "requested" and asked["permissions"][name]["state"] == "not_stated":
            gaps.append({"field": f"work.permissions.{name}", "reason": f"the task asks for {name} and the request does not state it",
                         "from": "task"})
    # The obligations cover the wishes of both texts, so that the receiver gets the rule for each action that the task names.
    both = {name: row if name in ("edit", "memory") else dict(state=permission_state(
        row["requested"] or part["permissions"][name]["requested"], row["refused"])) for name, row in permissions.items()}

    known, given = {}, []
    for name in inputs:
        pin = _file_digest(store, name) if _clean(name) else None
        if pin is None:
            gaps.append({"field": "inputs", "path": name, "from": "task",
                         "reason": "the input is absent, a link or out of the project; the assignment does not name it"})
        elif _clean(name) not in given:
            given.append(_clean(name))
            known[_clean(name)] = pin
    places, existing = [], {}
    for name in outputs:
        clean = _clean(name)
        path = clean and store.project / clean
        try:
            direct = bool(path) and path.resolve() == path
        except (OSError, RuntimeError):
            direct = False
        if not direct:
            gaps.append({"field": "outputs", "path": name, "from": "task",
                         "reason": "the output is a link or out of the project; the assignment does not name it"})
            continue
        if path.is_file():
            if permissions["edit"]["state"] == "refused" or _refused_file(permissions["edit"]["refused"], clean):
                # The assignment names no output that the request refuses.
                conflicts.append(dict(permission="edit", request_state=asked["permissions"]["edit"]["state"],
                                      task=f"write the existing file {clean}"))
                continue
            existing[clean] = _file_digest(store, clean)
            if permissions["edit"]["state"] == "not_stated":
                gaps.append({"field": "outputs", "path": clean, "from": "task",
                             "reason": "the file exists and the request states no permission to change it"})
        if clean not in places:
            places.append(clean)

    rows = []
    for row in context["instructions"]["items"]:
        rows.append({key: item for key, item in row.items() if key != "sha256"} if "path" in row else row)
        if "path" in row:
            known[row["path"]] = row["sha256"]
    exclusions = context["exclusions"]
    own = [dict(text=limit, origin="assignment", memory="working") for limit in request_parts(task)[1]
           if limit not in {row["text"] for row in exclusions["items"]}]
    assignment = dict(
        version=VERSION, task=task, request=request,
        work=dict(kinds=part["kinds"], permissions=permissions, authority="NONE",
                  obligations=obligation_rows([*BASE_OBLIGATIONS, *condition_obligations(part["kinds"], both)])),
        exclusions=dict(exclusions, total=exclusions["total"] + len(own), items=[*own, *exclusions["items"]]),
        instructions=dict(context["instructions"], items=rows),
        **{name: context[name] for name in ("decisions", "failures", "earlier_work")},
        inputs=given, outputs=places, returns=RETURNS)
    assignment["digest"] = digest(assignment)
    receipt = dict(version=VERSION, project=store.key, assignment=assignment, files=known, existing_outputs=existing)
    return dict(status="CONFLICT" if conflicts else "READY", assignment=assignment, receipt=receipt, conflicts=conflicts, gaps=gaps,
                authority="NONE")


def _receipt(store, value):
    _fields(value, ("version", "project", "assignment", "files", "existing_outputs"), (), "receipt")
    assignment = value["assignment"]
    require(value["version"] == VERSION, "receipt: unknown version")
    require(value["project"] == store.key, "receipt: it belongs to another project")
    require(type(assignment) is dict and assignment.get("digest") == digest(
        {key: item for key, item in assignment.items() if key != "digest"}), "receipt: the assignment differs from its digest")
    for name in ("files", "existing_outputs"):
        require(type(value[name]) is dict and all(type(pin) is str and SHA256.fullmatch(pin) for pin in value[name].values()),
                f"receipt.{name}: expected a SHA-256 for each path")
    return assignment


def _result(value):
    _fields(value, (), tuple(RETURNS), "result")
    require(type(value.get("assignment_digest", "")) is str, "result.assignment_digest: expected text")
    read = value.get("read", {})
    require(type(read) is dict and all(type(pin) is str for pin in read.values()), "result.read: expected a SHA-256 for each path")
    rows = value.get("obligations", [])
    require(type(rows) is list, "result.obligations: expected a list")
    found = {}
    for row in rows:
        _fields(row, ("id", "state"), ("evidence", "reason"), "result.obligations")
        require(type(row["id"]) is str and row["id"] not in found, "result.obligations: expected one row for each ID")
        require(row["state"] in ("used", "could_not_apply"), "result.obligations.state: expected used or could_not_apply")
        require(row.get("reason") is None or type(row["reason"]) is str, "result.obligations.reason: expected text")
        evidence = row.get("evidence") or []
        require(type(evidence) is list, "result.obligations.evidence: expected a list")
        for item in evidence:
            _fields(item, ("path", "sha256"), (), "result.obligations.evidence")
            require(type(item["path"]) is str and type(item["sha256"]) is str, "result.obligations.evidence: expected text")
        found[row["id"]] = dict(row, evidence=evidence)
    for name in ("written", "retained"):
        kept = value.get(name)
        require(kept is None or type(kept) is list and all(type(item) is str for item in kept), f"result.{name}: expected a list of texts")
    return read, found, value.get("written"), value.get("retained")


def check_delegation(store, value):
    """Compare the return of a receiver with the receipt and the present files. PASS says nothing about the work itself."""
    _fields(value, ("receipt", "result"), (), "delegate --check")
    effective = resolve(store, store.snapshot())
    require(effective["harness"], "harness off")
    receipt, result = value["receipt"], value["result"]
    assignment = _receipt(store, receipt)
    read, stated, written, retained = _result(result)
    permissions, outputs = assignment["work"]["permissions"], assignment["outputs"]
    # `failed` holds the facts that contradict the assignment, and `open_facts` the absent facts that the result needs.
    failed, open_facts, missing = [], [], []

    def absent(field, affects, **more):
        open_facts.append(field)
        missing.append(dict(field=field, affects=affects, **more))

    if "assignment_digest" not in result:
        absent("assignment_digest", "the identity of the assignment")
    elif result["assignment_digest"] != assignment["digest"]:
        failed.append(f"the result names the assignment {shortened(result['assignment_digest'], 64)} and the receipt holds {assignment['digest']}")

    policy = {os.path.relpath(path, store.project): pin for path, pin in effective["rule_files"].items()}
    present = {name: policy.get(name) if name not in assignment["inputs"] else _file_digest(store, name) for name in receipt["files"]}

    def in_outputs(name):
        return any(name == place or name.startswith(place + "/") and (store.project / place).is_dir() for place in outputs)

    def edit_refusal(name):
        """The reason why the assignment refuses a change of an existing file, or None."""
        if not in_outputs(name):
            return "the assignment does not name the file in `outputs`"
        if permissions["edit"]["state"] not in ("requested", "limited"):
            return f"the state of the permission edit is {permissions['edit']['state']}"
        limit = _refused_file(permissions["edit"]["refused"], name)
        return f"the request refuses it: {limit}" if limit else None

    effects = []

    def effect(path, permission, refusal, allowed, **more):
        effects.append(dict(path=path, permission=permission, state="refused" if refusal else "allowed", reason=refusal or allowed, **more))
        if refusal:
            failed.append(f"{path or 'memory'}: {refusal}")

    earlier = {**receipt["existing_outputs"], **{name: receipt["files"][name] for name in assignment["inputs"]}}
    changed = [name for name, pin in earlier.items() if _file_digest(store, name) != pin]
    for name in dict.fromkeys([*changed, *(written or ())]):
        clean = _clean(name)
        if clean is None:
            effect(name, "edit", "the path is out of the project", "")
        elif clean in earlier or clean in receipt["files"]:
            if name in changed or clean not in changed:
                effect(clean, "edit", edit_refusal(clean), "the assignment names the file in `outputs` and the request asks for a change")
        elif not in_outputs(clean):
            effect(clean, "edit", "the assignment does not name the file in `outputs`", "")
        else:
            effect(clean, None, None, "a new file that the assignment names in `outputs`")
            if _file_digest(store, clean) is None:
                absent("written", "the effects; the file is absent, a link or out of the project", id=clean)
    if written is None:
        absent("written", "the effects; the result does not name the written files")
    else:
        names = {_clean(name) for name in written}
        missing += [dict(field="written", id=name, affects="the effects; the file changed and the result does not name it")
                    for name in changed if name not in names]
    missing += [dict(field="outputs", id=name, affects="the outputs; the file is absent") for name in outputs
                if not (store.project / name).exists()]
    if retained is None:
        absent("retained", "the effects; the result does not name the texts that stay in memory")
    memory = permissions["memory"]["state"]
    for kept in retained or ():
        limit = _refused_object(permissions["memory"]["refused"], kept) if memory == "limited" else None
        effect(None, "memory", f"the request refuses it: {limit}" if limit else None if memory in ("requested", "limited") else
               f"the state of the permission memory is {memory}", "the request asks to keep a fact", text=kept)
    refused = {row["path"] for row in effects if row["state"] == "refused"}
    edited = {name for name in changed if name not in refused}

    instructions = []
    for name, pin in receipt["files"].items():
        now, seen = present[name], read.get(name)
        if seen is None:
            row = "not_read", "the result gives no digest for the file"
            absent("read", "the instructions; the result gives no digest for the file", id=name)
        elif seen not in (pin, now):
            row = "differs", "the digest of the receiver agrees with no known version of the file"
            failed.append(f"{name}: {row[1]}")
        elif now != pin and (name not in edited or seen != pin):
            row = "changed", "the file changed after the assignment" if now else "the file is absent after the assignment"
            absent("read", "the instructions; the file changed after the assignment", id=name)
        else:
            row = "read", "the digest of the receiver agrees with the receipt"
        instructions.append(dict(path=name, state=row[0], reason=row[1]))
    for name in sorted(policy.keys() - receipt["files"].keys()):
        instructions.append(dict(path=name, state="changed", reason="the instruction file is new after the assignment"))
        absent("read", "the instructions; the instruction file is new after the assignment", id=name)

    obligations = []
    for item in assignment["work"]["obligations"]:
        ident, row = item["id"], stated.get(item["id"])
        if row is None:
            answer = "missed", "the result does not name the obligation"
        elif row["state"] == "could_not_apply":
            answer = "could_not_apply", row.get("reason") or "the receiver gives no reason"
        elif not row["evidence"]:
            answer = "not_verified", "the result names no evidence"
        else:
            pins = [(proof["path"], proof["sha256"], _file_digest(store, proof["path"])) for proof in row["evidence"]]
            differs, unread = [name for name, pin, now in pins if now and now != pin], [name for name, _, now in pins if now is None]
            answer = ("not_verified", f"the digest differs for {', '.join(differs)}") if differs else (
                "not_verified", f"absent, a link or out of the project: {', '.join(unread)}") if unread else (
                "verified", "the project holds each named file with the stated digest")
            if differs:
                failed.append(f"{ident}: {answer[1]}")
        if answer[0] != "verified":
            absent("obligations", f"the obligation; {answer[1]}", id=ident)
        obligations.append(dict(id=ident, state=answer[0], reason=answer[1]))
    unknown = [ident for ident in stated if ident not in {item["id"] for item in assignment["work"]["obligations"]}]
    word = "FAIL" if failed else "UNKNOWN" if open_facts else "PASS"
    return dict(flags(word, missing=missing), obligations=obligations, instructions=instructions, effects=effects,
                **({"contradictions": failed} if failed else {}), **({"unknown_obligations": unknown} if unknown else {}),
                scope=SCOPE, authority="NONE")

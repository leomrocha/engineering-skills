"""Prepare, verify and check delegated work. Record separate confirmed owner decisions."""

from fnmatch import fnmatch
from hashlib import file_digest
import os
from pathlib import Path, PurePosixPath
import re
import stat

from .checks import check_warning
from .flags import flags
from .operations import BASE_OBLIGATIONS, PREPOSITION, project_file, recall_page, request_parts, request_work, shortened
from .policy import resolve
from .requests import (NEW_FILE, PERMISSIONS, condition_obligations, named_kinds, names_action, names_change, obligation_rows, permission_state,
                       restriction_body)
from .state import FUNCTION_WORDS, digest, object_terms, printable, require

VERSION = 1
SHA256 = re.compile("[0-9a-f]{64}")
RETURN_READ = re.compile(r"(?:read\w*|open\w*|access\w*|inspect\w*|consult\w*|view\w*|lis(?:e[sz]|tre)|ouvr\w*|acc[eé]d\w*)\b", re.I)
RETURN_READ_ALL = re.compile(r"(?:anything|(?:any\s+|all\s+|the\s+)?files?(?:\s+at all)?)[.!]?", re.I)


def return_protocol():
    from .interface import find

    return find("delegate")["worker_return"]


SCOPE = ("The check compares the named files, digests and evidence with the assignment. It does not prove that the work is correct. "
         "It checks reported writes and distinguishes filesystem changes from worker effects. "
         "Its filesystem scan covers pinned files and new files in `outputs`.")
# Words that name no object of a restriction: "any file" concerns each file.
_GENERAL = {"anything", "nothing", "something", "everything", "file", "fichier", "aucun", "aucune", "rien", "content",
            "without", "sans", "unchanged", "untouched", "leave", "keep", "no", "never", "avoid", "must", "folder", "directory",
            "directorie", "dossier", "repertoire", "other", "s", "request", "task", "job", "work", "last", "allowed", "permitted", "forbidden"}
_EXCEPTION = re.compile(r"\b(?:except(?:\s+for)?|other\s+than|apart\s+from|aside\s+from|sauf|hormis|[àa]\s+part)\b", re.I)
_LIST = re.compile(r"\s*,\s*(?:(?:or|and|nor|et|ou|ni)\s+)?|\s+(?:or|and|nor|et|ou|ni)\s+", re.I)
_CHANGE_OF = re.compile(r"(?:(?:any|an?|the|no|further|more|de|des)\s+)*(?:changes?|corrections?|fix(?:es)?|repairs?|updates?|modifications?|edits?)\s+(?:to|of|in|on)\s+", re.I)
_LIGHT = re.compile(r"(?:mak|do|perform|apply|execut|carry)\w*$", re.I)
_PATH = re.compile(r"[\w.*?~-]*(?:/[\w.*?-]*)+")
_EDIT_PROTECTED_OBJECT = re.compile(
    r"(?:[\w.-]+\.[\w-]+|(?:historic(?:al)?|archived|retained|prior|original|recorded)\s+"
    r"(?:evidence|observations?|outcomes?|receipts?|results?))", re.I
)
_CODE = re.compile(r"[^\W\d_]+[ -]?\d+")
_PART = re.compile(r"\s*[,;:]\s*(?:(?:and|then|but|et|puis|mais)\s+)*|\s+(?:(?:and|then|but|et|puis|mais)\s+)+", re.I)
_VERB = re.compile(r"(?:please\s+)?([^\W\d_]{2,})(?:\s+(?:up|out|down|off))?\s+(?:the|an?|it|them|these|those|all|any|each|every|its|their|our|le|la|les|un|une|ces|ses|leurs?)\b", re.I)
# These words open a part of a task that changes nothing, or a part without a verb.
_READING = FUNCTION_WORDS | PREPOSITION | frozenset("""
report list describe summarise summarize state name return give tell note collect count calculate estimate assess evaluate analyse analyze
because while where whose between inside outside near without behind above below during per via toward towards against along across around
through beside beyond including only not d\u00e9cris liste donne calcule analyse r\u00e9sume pendant chez vers contre selon""".split())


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


def _request_text(value, name):
    """Return a request or a task. It can have several lines; another control character stops the command."""
    require(type(value) is str and value.strip(), f"delegate.{name}: expected text")
    # TODO: the code after this check must handle the missing value
    check_warning(all(printable(line.replace("\t", " ")) for line in re.split(r"\r\n|\r|\n", value)),
                  f"delegate.{name}: the text holds a control character")
    return value


def _file_digest(store, name):
    """Return the SHA-256 of a direct project file, or None for an absent file, a link and a path out of the project."""
    try:
        return digest(project_file(store, name).read_bytes())
    except (OSError, RuntimeError, ValueError):
        return None


def _direct_output(store, name):
    """Check the location again on return. A folder or its parent may now be a link."""
    try:
        path = store.project / name
        return _clean(name) == name and ".git" not in path.relative_to(store.project).parts and path.resolve() == path
    except (OSError, RuntimeError, ValueError):
        return False


def _output_files(store, place):
    """Return the present files of one output: the file itself, or each file below a folder. A link and `.git` stay out."""
    path = store.project / place
    if path.is_file():
        return [place]
    found = []
    for folder, names, files in os.walk(path):
        names[:] = sorted(name for name in names if name != ".git")
        found += [(Path(folder) / name).relative_to(store.project).as_posix() for name in sorted(files)
                  if name != ".git" and not (Path(folder) / name).is_symlink()]
    return found


def _rules(rows):
    """Return the identity of each owner rule, so that the check finds a rule that is new, changed or withdrawn."""
    return {f"{row['reference']['id']} revision {row['reference']['revision']}": digest([row["reference"], row["eligibility"]])
            for row in rows if row.get("reference", {}).get("kind") == "decision-rule"}


def _fold(word):
    """Give a plural and its singular one form."""
    return word[:-3] + "y" if len(word) > 4 and word.endswith("ies") else word[:-1] if len(word) > 3 and word.endswith("s") and word[-2] != "s" else word


def _words(value):
    return {_fold(term.text) for term in object_terms(value) if term.text == "plan" or term.text not in FUNCTION_WORDS} - _GENERAL  # a plan is an object here


def _subjects(value):
    """Return the words and the names with a number that can identify an object. A number alone identifies none."""
    return {word for word in _words(value) if len(word) > 2 and not word.isnumeric()} | {
        re.sub(r"[ -]", "", found).casefold() for found in _CODE.findall(value)}


def _objects(limit):
    """Return the words of each object that a restriction names. Its verb names no object."""
    found = []
    for item in _LIST.split(_EXCEPTION.split(limit, maxsplit=1)[0]):
        body = restriction_body(item.strip())
        first = re.match(r"[\w-]+", body)
        if first and (names_action(first[0]) or _LIGHT.match(first[0])):
            body = body[first.end():].lstrip()
            body = _CHANGE_OF.sub("", body, count=1) if _CHANGE_OF.match(body) else body
        elif body == item.strip():  # "The drawing must not be edited"
            body = " ".join(word for word in body.split() if not (re.search(r"(?:ed|\u00e9e?s?)$", word) and names_action(word)))
        if words := _words(body):
            found.append(words)
    return found


def _refused_object(refused, asked, ignored=frozenset()):
    """Return the first refused text with an object that the other text names. A plural and its singular agree."""
    words = _words(asked)
    return next((limit for limit in refused if any(named - ignored and named - ignored <= words for named in _objects(limit))), None)


def _names_file(value, name, project, new):
    """True when a text names a file by its path, a folder of its path, its name or its name without the extension."""
    path, value = PurePosixPath(name.casefold()), value.replace(f"{project}/", "").casefold()
    for mention in _PATH.findall(value):
        item = re.sub(r"^(?:\./)+", "", mention).rstrip("/.")
        if item and (f"/{item}/" in f"/{path}/" or "*" in item and (fnmatch(str(path), item) or fnmatch(str(path), item + "/*"))):
            return True
    names = {*path.parts[:-1], *([path.name] if path.suffix or not new else []), *([path.stem] if len(path.stem) > 2 and not new else [])}
    rest = _PATH.sub(" ", value)
    return any(re.search(r"(?<![\w-])" + re.escape(item) + r"(?![\w-])", rest) for item in names)


def _refused_file(refused, name, project, new=False):
    """Return the refused text that protects a file: by its path, by a folder that holds it, or by the words of its name.

    A new file is refused by its folder, by its own name, or by a restriction on new files.
    """
    path = PurePosixPath(name)
    # A hyphenated folder label is not an alias for every word inside that label.
    # Match natural-language objects against whole path components; literal paths
    # and exact file/folder names still use _names_file below.
    words = {_fold(part.casefold()) for part in path.parent.parts} | (set() if new else _words(path.name))
    for limit in refused:
        head, *exception = _EXCEPTION.split(limit, maxsplit=1)
        if exception and _names_file(exception[0], name, project, new):
            continue
        if _names_file(head, name, project, new) or any(named <= words for named in _objects(_PATH.sub(" ", head))) or new and NEW_FILE.search(head):
            return limit
    return None


def _scoped_edit_refusal(limit):
    """Recognize a literal project path or a specifically qualified prior record."""
    for item in _LIST.split(limit):
        body = restriction_body(item.strip())
        verb, _, subject = body.partition(" ")
        if not (names_action(verb) or _LIGHT.fullmatch(verb)):
            return False
        subject = _CHANGE_OF.sub("", subject, count=1).strip().rstrip(".")
        subject = re.sub(r"^the\s+", "", subject, flags=re.I).strip("`")
        literal_path = _PATH.fullmatch(subject) and _clean(subject) == subject and not re.search(r"[*?~]", subject)
        if not (literal_path or _EDIT_PROTECTED_OBJECT.fullmatch(subject)):
            return False
    return True


def _permissions(asked, task):
    """Join the permissions of the request and of the task. No state is wider than the state of the request."""
    joined, conflicts = {}, []
    for name in PERMISSIONS:
        owner, part = asked["permissions"][name], task["permissions"][name]
        refused = list(dict.fromkeys([*owner["refused"], *part["refused"]]))
        worker_refuses = part["state"] == "refused"
        if worker_refuses and name == "edit" and owner["requested"]:
            worker_refuses = not all(_scoped_edit_refusal(limit) for limit in part["refused"])
        joined[name] = dict(state="refused" if owner["state"] == "refused" or worker_refuses else
                            permission_state(owner["requested"], refused), requested=owner["requested"], refused=refused)
        wants = part["requested"]
        if name == "edit" and not wants and "execution" in task["kinds"] and "execution" not in asked["kinds"]:
            wants = task["execution"]
        limit = _refused_object(owner["refused"], ". ".join(wants)) if owner["state"] == "limited" and wants else None
        if wants and (owner["state"] == "refused" or limit or owner["state"] == "not_stated" and name in ("edit", "memory")):
            conflicts.append(dict(permission=name, request_state=owner["state"], task=". ".join(wants), **({"refused": limit} if limit else {})))
    return joined, conflicts


def _stopped(asked, part, task):
    """Return the stop order of the request that the task continues, and True when the words decide it."""
    if part["permissions"]["cancellation"]["requested"] or not (part["kinds"] or re.search(r"\b(?:continu|resum|finish|poursui|reprend)", task, re.I)):
        return None, True
    kinds, other, words = set(part["kinds"]), set(asked["kinds"]), _words(task)
    for order in asked["permissions"]["cancellation"]["requested"]:
        stopped = named_kinds(order)
        objects = {word for word in _words(re.sub(r"^\W*(?:please\s+)?[\w'\u2019]+", "", restriction_body(order)))
                   if not named_kinds(word) and not re.match(r"continu|resum|poursui", word)}
        if stopped and kinds and not stopped & kinds or not objects <= words:
            continue
        # Without an object or a kind in the order, other work of the request can ask for the task.
        if kinds and kinds <= other and not (objects and stopped):
            if objects:
                return order, False
            continue
        return order, True
    return None, True


def _unread_parts(task):
    """Return each part of a task that starts with a verb without a known kind, and each changing action in its -ing form."""
    found = []
    for goal in request_parts(task)[0]:
        for part in _PART.split(goal):
            verb, work = _VERB.match(part), request_work(part)
            unknown = verb and verb[1].casefold() not in _READING and not work["kinds"] and all(
                row["state"] == "not_stated" for row in work["permissions"].values())
            if unknown or "execution" not in work["kinds"] and any(names_change(word) for word in re.findall(r"\b\w+ing\b", part)):
                found.append(part.strip())
    return list(dict.fromkeys(found))


def _discussion_stopped(spec, request, task):
    """Match current stops to the decision and participants before opening shared evidence."""
    scope = " ".join(["discussion", spec["id"], spec["decision"],
                      *(value for row in spec["participants"] for value in row.values())])
    words = _words(scope)
    kinds = named_kinds(scope.replace("-", " "))
    for text in (request, task):
        parts = request_parts(text)
        orders = request_work(text, parts)["permissions"]["cancellation"]["requested"]
        for goal in parts[0]:
            if re.fullmatch(r"(?:please\s+)?(?:cancel|annule[rz]?)\s+(?:(?:the|la)\s+)?(?:discussion\s+)?"
                            + re.escape(spec["id"]) + r"(?:\s+discussion)?", goal, re.I):
                return True
        for limit in parts[1]:
            body = restriction_body(limit)
            if re.match(r"(?:discuss(?:ions?)?|discuter|discutez?)\b", body, re.I):
                orders.append(body)
        for order in orders:
            target = re.sub(r"^\W*(?:please\s+)?[\w'’]+", "", restriction_body(order))
            if _words(target) <= words and named_kinds(target) <= kinds:
                return True
    return False


def delegate(store, value):
    """Return the assignment for the receiver and the receipt for the caller. The digests of the files stay in the receipt."""
    if isinstance(value, dict) and "verify" in value:
        _fields(value, ("verify",), (), "delegate verification")
        return verify_worker(store, value["verify"])
    _fields(value, ("request", "task"), ("inputs", "outputs", "handoff", "discussion", "evidence_lookup"), "delegate")
    request, task = (_request_text(value[name], name) for name in ("request", "task"))
    inputs, outputs = (_paths(value.get(name, []), name) for name in ("inputs", "outputs"))
    state = store.snapshot()
    if "discussion" in value:
        from .handoffs import discussion_view

        require(not inputs and not outputs and "handoff" not in value and "evidence_lookup" not in value,
                "discussion shares only its explicitly permitted evidence and starts no handoff or evidence lookup")
        result = discussion_view(store, state, value["discussion"], _file_digest,
                                 stopped=lambda spec: _discussion_stopped(spec, request, task))
        return dict(status=result["status"], discussion=result, authority="NONE")
    evidence_lookup = value.get("evidence_lookup")
    if evidence_lookup is not None:
        _fields(evidence_lookup, ("query", "sources"), (), "delegate.evidence_lookup")
        query = _request_text(evidence_lookup["query"], "evidence_lookup.query")
        sources = evidence_lookup["sources"]
        require(type(sources) is list and sources and all(
            source in ("documents", "helpers", "procedures") for source in sources)
            and len(sources) == len(set(sources)),
            "delegate.evidence_lookup.sources: name distinct local documents, helpers or procedures")
        lookups = []
        for source in sources:
            found = recall_page(store, state, query, sources=(source,), limit=5)
            lookups.append(dict(source=source, references=found["references"],
                                source_state=next(row for row in found["sources"] if row["source"] == source),
                                next=found.get("next")))
    handoff = None
    if "handoff" in value:
        from .handoffs import prepare

        handoff = prepare(store, state, value["handoff"], _file_digest)
        require(handoff["format"] != "chat" or not outputs, "chat handoff cannot declare artifact outputs")
        sources = handoff.get("requirements", {}).get("sources", {}).values()
        if "plan" in handoff:
            inputs = list(dict.fromkeys([*inputs, handoff["plan"]["path"], *(pin["path"] for pin in sources)]))
    page = recall_page(store, state, request)
    context = page["context"]
    asked, part = request_work(request), request_work(task)
    part["execution"] = [task] if "execution" in part["kinds"] else []
    permissions, conflicts = _permissions(asked, part)
    gaps = [dict(row, **{"from": "request"}) for row in context["gaps"]]
    if not part["kinds"]:
        gaps.append({"field": "work.kinds", "reason": "the English and French words of the task name no kind of work; read the task",
                     "from": "task"})
    else:
        gaps += [{"field": "work.kinds", "reason": f"the words of a part of the task name no known kind of work; compare it with the request: {row}",
                  "from": "task"} for row in _unread_parts(task)]
    order, decided = _stopped(asked, part, task)
    if order and decided:
        conflicts.append(dict(permission="cancellation", request_state=asked["permissions"]["cancellation"]["state"], task=task, refused=order))
    elif order:
        gaps.append({"field": "work.permissions.cancellation", "from": "task",
                     "reason": f"the task names the object of a stop order and the request also asks for work of this kind: {order}"})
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
        if not clean or not _direct_output(store, clean):
            gaps.append({"field": "outputs", "path": name, "from": "task",
                         "reason": "the output is a link or out of the project; the assignment does not name it"})
            continue
        edit, folder = permissions["edit"], path.is_dir()
        old = path.is_file()
        limit = _refused_file(edit["refused"], f"{clean}/file" if folder else clean, store.project, new=not old)
        # New files can enter a folder that holds refused files. "Do not create any file" leaves the present files of a permitted edit.
        if old and edit["state"] == "refused" or limit and not (
                folder and edit["state"] == "limited" and not _refused_file([row for row in edit["refused"] if not NEW_FILE.search(row)],
                                                                         f"{clean}/file", store.project, new=True)):
            # The assignment names no output that the request refuses.
            conflicts.append(dict(permission="edit", request_state=asked["permissions"]["edit"]["state"],
                                  task=f"write the {'existing file' if old else 'folder' if folder else 'new file'} {clean}",
                                  **({"refused": limit} if limit else {})))
            continue
        present = _output_files(store, clean) if old or folder else []
        for item in present:
            if pin := _file_digest(store, item):
                existing[item] = pin
            else:
                gaps.append({"field": "outputs", "path": item, "from": "task", "reason": "the file is unreadable; the check finds no change of it"})
        if present and edit["state"] == "not_stated":
            gaps.append({"field": "outputs", "path": clean, "from": "task",
                         "reason": "the file exists and the request states no permission to change it" if old else
                         f"the folder holds {len(present)} files and the request states no permission to change them; new files only"})
        elif present and folder and edit["state"] == "refused":
            gaps.append({"field": "outputs", "path": clean, "from": "task",
                         "reason": f"the folder holds {len(present)} files and the request refuses a change of them; new files only"})
        elif old and not _words(clean) & _words(". ".join(edit["requested"])):
            gaps.append({"field": "outputs", "path": clean, "from": "task",
                         "reason": "the request asks for a change and its words do not name this file; compare the file with the request"})
        if clean not in places:
            places.append(clean)

    if not outputs and (handoff is None or handoff["format"] != "chat"):
        gaps.append({"field": "outputs", "from": "task",
                     "reason": "the assignment names no output. For a chat answer supply a chat handoff and cite exact passages. Otherwise name the output file."})

    rows = []
    for row in context["instructions"]["items"]:
        rows.append({key: item for key, item in row.items() if key != "sha256"} if "path" in row else row)
        if "path" in row:
            known[row["path"]] = row["sha256"]
    exclusions = context["exclusions"]
    own = [dict(text=limit, origin="assignment", memory="working") for limit in request_parts(task)[1]
           if limit not in {row["text"] for row in exclusions["items"]}]
    protocol = return_protocol()
    assignment = dict(
        version=VERSION, task=task, request=request,
        return_protocol={key: protocol[key] for key in ("versions", "encoding", "version_field")},
        work=dict(kinds=part["kinds"], permissions=permissions, authority="NONE",
                  obligations=obligation_rows([*BASE_OBLIGATIONS, *condition_obligations(part["kinds"], both)])),
        exclusions=dict(exclusions, total=exclusions["total"] + len(own), items=[*own, *exclusions["items"]]),
        instructions=dict(context["instructions"], items=rows),
        **{name: context[name] for name in ("decisions", "failures", "counterexamples", "unfinished", "earlier_work", "reported_work")},
        inputs=given, outputs=places, returns={name: row["description"] for name, row in protocol["fields"].items()},
        return_builder={"command": "eng_sk delegate --build-return", "instructions": [
            "Before reading each file, check its issued path, the current host permission and the assignment exclusions.",
            "Record the SHA-256 of the bytes you actually read. Keep that value if the file later changes.",
            "Write permitted evidence first. Send the assignment, read observations, obligation states, evidence references, written paths and retained text to the builder on standard input.",
            "Supply the SHA-256 you observed for each evidence file. The builder opens files only under an independently trusted assignment. A path alone requires that authority.",
            "Keep the builder diagnostics with the attempt. Send its result to the coordinator for checking against the separate receipt.",
        ]})
    if handoff:
        assignment["handoff"] = handoff
    if evidence_lookup is not None:
        assignment["evidence_candidates"] = dict(query=query, lookups=lookups, authority="NONE",
            instruction="Open each applicable project source and check its scope before use. A candidate grants no authority.")
    assignment["digest"] = digest(assignment)
    receipt = dict(version=VERSION, project=store.key, assignment=assignment, files=known, existing_outputs=existing,
                   rules=_rules(page["required"]))
    return dict(status="CONFLICT" if conflicts else "READY", assignment=assignment, receipt=receipt, conflicts=conflicts, gaps=gaps,
                authority="NONE")


def record_discussion(store, given):
    """Record a discussion decision after the existing terminal owner confirmation."""
    from .handoffs import record_discussion as record

    return record(store, given, _file_digest)


def record_handoff(store, given):
    """Record an assignment decision after interactive owner confirmation."""
    from .handoffs import record_assignment

    if given["action"] == "handoff_issue":
        _receipt(store, given.get("receipt"))
    return record_assignment(store, given, _file_digest)


def _worker_check(store, receipt, current, phase, worker, read, effect=None):
    assignment, files = receipt["assignment"], receipt["files"]
    require(current is not None, "no current coordinator issue for this check")
    require(worker == assignment["handoff"]["worker"], "worker differs from the issued assignment")
    require(read == files, "worker must reopen each issued input and prerequisite")
    require(phase in ("start", "before_effect") and ((effect is None) == (phase == "start")),
            "worker check requires an exact start or pre-effect target")
    if effect is not None:
        require(isinstance(effect, str) and effect in assignment["outputs"] and _direct_output(store, effect),
                "worker effect is outside the named output targets")
        permission = assignment["work"]["permissions"]["edit"]
        require(permission["requested"] and not _refused_file(permission["refused"], effect, store.project,
                                                               new=effect not in receipt["existing_outputs"]),
                "worker effect is not permitted by the original restrictions")
    return dict(status="READY", phase=phase, worker=worker, effect=effect, issue=current, read_digest=digest(read),
                authority="NONE")


def verify_worker(store, value, *, live_current=None, host_worker=None):
    """Check the phase. Only the effect-owning host can supply an observed worker identity."""
    from .handoffs import current_assignment

    _fields(value, ("receipt", "phase", "worker", "read"), ("effect",), "worker verification")
    receipt = value["receipt"]
    assignment = _receipt(store, receipt)
    require(assignment.get("handoff"), "worker verification requires a plan-bound assignment")
    current = current_assignment(store, store.snapshot(), receipt, _file_digest, live_current=live_current)
    answer = _worker_check(store, receipt, current, value["phase"], value["worker"],
                           value["read"], value.get("effect"))
    require(host_worker is None or host_worker == answer["worker"], "host observed a different worker")
    if value["phase"] == "before_effect":
        effect = value["effect"]
        path = store.project / effect
        require((not path.exists() or path.is_file()) and _file_digest(store, effect) == receipt["existing_outputs"].get(effect),
                "worker output changed after issue or is not a file")
        require(current == current_assignment(store, store.snapshot(), receipt, _file_digest, live_current=live_current),
                "assignment authority changed during the pre-effect check")
    return dict(answer, worker_observation="HOST_OBSERVED" if host_worker is not None else "UNVERIFIED",
                effect_gate=("HOST_CONTROLLED" if host_worker is not None else "BLOCKED")
                if value["phase"] == "before_effect" else "NOT_APPLICABLE")


def _assignment_digest(assignment, field):
    require(type(assignment) is dict and assignment.get("digest") == digest(
        {key: item for key, item in assignment.items() if key != "digest"}), f"{field}: the assignment differs from its digest")
    return assignment["digest"]


def _receipt(store, value):
    _fields(value, ("version", "project", "assignment", "files", "existing_outputs"), ("rules",), "receipt")
    assignment = value["assignment"]
    require(value["version"] == VERSION, "receipt: unknown version")
    require(value["project"] == store.key, "receipt: it belongs to another project")
    _assignment_digest(assignment, "receipt")
    for name in ("files", "existing_outputs"):
        require(type(value[name]) is dict and all(type(pin) is str and SHA256.fullmatch(pin) for pin in value[name].values()),
                f"receipt.{name}: expected a SHA-256 for each path")
    require(type(value.get("rules", {})) is dict, "receipt.rules: expected an object")
    return assignment


def _result(value, assignment):
    protocol = return_protocol()
    field = protocol["version_field"]
    _fields(value, (), (*protocol["fields"], field), "result")
    if field in value:
        advertised = assignment.get("return_protocol", {})
        version = value[field]
        require(type(version) is int and version in advertised.get("versions", ())
                and version in protocol["versions"] and advertised.get("encoding") == protocol["encoding"],
                "result: unknown or unadvertised return version")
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
            if type(item) is dict and "chat" in item and assignment.get("handoff", {}).get("format") == "chat":
                _fields(item, ("chat",), (), "result.obligations.evidence")
            else:
                _fields(item, ("path", "sha256"), (), "result.obligations.evidence")
                require(type(item["path"]) is str and type(item["sha256"]) is str,
                        "result.obligations.evidence: expected text")
        found[row["id"]] = dict(row, evidence=evidence)
    for name in ("written", "retained"):
        kept = value.get(name)
        require(kept is None or type(kept) is list and all(type(item) is str for item in kept), f"result.{name}: expected a list of texts")
    return read, found, value.get("written"), value.get("retained")


def _return_file_digest(store, path):
    """Hash the permitted regular file without following a link in any path component."""
    from .incidents import _secure_open

    direct = project_file(store, path)
    require(direct.stat().st_nlink == 1, "expected a direct project file with one name")
    with os.fdopen(_secure_open(store.project, path, os.O_RDONLY), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "expected a direct project file with one name")
        pin = file_digest(stream, "sha256").hexdigest()
        after = os.fstat(stream.fileno())
        require((info.st_size, info.st_mtime_ns, info.st_ctime_ns) == (after.st_size, after.st_mtime_ns, after.st_ctime_ns),
                "the project file changed during readback")
        return pin


def _return_read_refusals(assignment):
    """Collect file-access exclusions separately from edit and retention restrictions."""
    rows = assignment["exclusions"]["items"]
    require(type(rows) is list and all(type(row) is dict and type(row.get("text")) is str for row in rows),
            "assignment.exclusions.items: expected a list of exclusions with text")
    return [body for row in rows if RETURN_READ.match(body := restriction_body(row["text"]).strip())]


def _return_read_refusal(store, path, restrictions):
    """Identify protected paths without consulting the filesystem."""
    from .project_graph import _protected, relative

    try:
        parts = relative(path).parts
    except ValueError:
        return "protected_path", "the path is not a direct project-relative locator"
    if _protected(parts):
        return "protected_path", "project protection excludes this path"
    if _refused_file(restrictions, path, store.project):
        return "protected_path", "the assignment excludes reading this path"
    for refusal in restrictions:
        head, *exception = _EXCEPTION.split(refusal, maxsplit=1)
        if RETURN_READ_ALL.fullmatch(head[RETURN_READ.match(head).end():].strip()) and not (
                exception and _names_file(exception[0], path, store.project, False)):
            return "protected_path", "the assignment excludes reading this path"
    return None


def build_return(store, value, *, trusted_assignment_digest=None):
    """Build a worker draft. Only the current trusted host may supply the separate digest."""
    from .handoffs import return_read_authority

    _fields(value, ("assignment",), ("return_version", "read", "obligations", "written", "retained"),
            "delegate --build-return")
    assignment = value["assignment"]
    assignment_digest = _assignment_digest(assignment, "assignment")
    state = store.snapshot()
    effective = resolve(store, state)
    require(effective["harness"], "harness off")
    inputs = set(_paths(assignment["inputs"], "assignment.inputs")) | {
        row["path"] for row in assignment["instructions"]["items"] if "path" in row}
    outputs = _paths(assignment["outputs"], "assignment.outputs")
    ids = [row["id"] for row in assignment["work"]["obligations"]]
    restrictions = _return_read_refusals(assignment)
    result = dict(assignment_digest=assignment_digest, return_version=value.get("return_version", VERSION),
                  read=value.get("read", {}), obligations=value.get("obligations", []),
                  written=value.get("written", []), retained=value.get("retained", []))
    require(type(result["read"]) is dict and all(type(path) is str and type(pin) is str and SHA256.fullmatch(pin)
                                                for path, pin in result["read"].items()),
            "result.read: expected a SHA-256 for each path")
    # Validate the entire packet before touching any submitted path. File evidence
    # may omit its digest because the builder computes that digest below.
    normalized = []
    for row in result["obligations"] if type(result["obligations"]) is list else []:
        require(type(row) is dict, "result.obligations: expected an object for each obligation")
        evidence = row.get("evidence", [])
        require(type(evidence) is list, "result.obligations.evidence: expected a list")
        proofs = []
        for item in evidence:
            if type(item) is dict and "path" in item:
                _fields(item, ("path",), ("sha256",), "result.obligations.evidence")
                require("sha256" not in item or type(item["sha256"]) is str and SHA256.fullmatch(item["sha256"]),
                        "result.obligations.evidence.sha256: expected a SHA-256 digest")
                proofs.append(dict(sha256="", **item) if "sha256" not in item else item)
            elif type(item) is dict and "chat" in item:
                span = _fields(item["chat"], ("start", "end", "sha256"), (), "result.obligations.evidence.chat")
                require(type(span["start"]) is int and type(span["end"]) is int and 0 <= span["start"] < span["end"]
                        and type(span["sha256"]) is str and SHA256.fullmatch(span["sha256"]),
                        "result.obligations.evidence.chat: expected byte offsets and a SHA-256 digest")
                proofs.append(item)
            else:
                proofs.append(item)
        normalized.append(dict(row, evidence=proofs))
    read, claims, _, _ = _result(dict(result, obligations=normalized if type(result["obligations"]) is list
                                     else result["obligations"]), assignment)
    require(result["written"] is not None and result["retained"] is not None,
            "result.written and result.retained: expected lists")

    authority = return_read_authority(store, state, assignment, effective,
                                      trusted_assignment_digest=trusted_assignment_digest)
    diagnostics = []
    pins = {}

    def diagnose(field, code, reason, **location):
        diagnostics.append(dict(field=field, code=code, reason=reason, **location))

    def readback(field, path, named, *, output_child=False, **location):
        refusal = _return_read_refusal(store, path, restrictions)
        if refusal:
            diagnose(field, *refusal, path=path, **location)
            return None, False
        # Without readback authority, check a reported child path lexically and
        # leave the output directory check to the coordinator.
        if not (named or output_child and (authority is not None or _in_outputs(store, path, outputs))):
            diagnose(field, "unissued_path", "the assignment does not name this file as an input, instruction or evidence output",
                     path=path, **location)
            return None, False
        if authority:
            diagnose(field, "readback_authority_unavailable", authority, path=path, **location)
            return None, True
        if path not in pins:
            try:
                pins[path] = _return_file_digest(store, path)
            except (OSError, RuntimeError, ValueError):
                pins[path] = None
        if pins[path] is None:
            diagnose(field, "inaccessible_path", "the builder cannot read a direct project file at this path", path=path, **location)
        return pins[path], True

    for path in sorted(inputs - read.keys()):
        diagnose("read", "missing_read", "the worker supplies no observation of the input bytes", path=path)
    result["read"] = {path: pin for path, pin in read.items() if path in inputs}
    for path, observed in read.items():
        now, _ = readback("read", path, path in inputs)
        if now and now != observed:
            diagnose("read", "changed_path", "current bytes differ from the worker's observation",
                     path=path, observed_sha256=observed, current_sha256=now)

    result["obligations"] = []
    for ident in dict.fromkeys([*ids, *claims]):
        if ident not in claims:
            diagnose("obligations", "missing_decision", "the worker supplies no state for this obligation", id=ident)
            continue
        row = claims[ident]
        if ident not in ids:
            diagnose("obligations", "unissued_obligation", "the assignment does not issue this obligation", id=ident)
            result["obligations"].append(dict(row, evidence=[]))
            continue
        if not row["evidence"]:
            diagnose("obligations.evidence", "missing_evidence", "the worker supplies no evidence for this obligation", id=ident)
        evidence = []
        for proof in row["evidence"]:
            if "chat" in proof:
                evidence.append(proof)
                continue
            path = proof["path"]
            now, permitted_claim = readback("obligations.evidence", path, path in inputs or path in outputs,
                                            output_child=any(path.startswith(place + "/") for place in outputs), id=ident)
            observed = proof["sha256"]
            if now and observed and observed != now:
                diagnose("obligations.evidence", "changed_path", "current bytes differ from the worker's evidence digest",
                         id=ident, path=path, observed_sha256=observed, current_sha256=now)
            if permitted_claim and (observed or now):
                evidence.append(dict(path=path, sha256=observed or now))
        if len(evidence) != len(row["evidence"]) and evidence:
            diagnose("obligations.evidence", "incomplete_evidence", "only these evidence references are available",
                     id=ident, evidence=evidence)
            evidence = []
        result["obligations"].append(dict(row, evidence=evidence))
    _result(result, assignment)
    return dict(status="BUILT", result=result, diagnostics=diagnostics, authority="NONE")


def _in_outputs(store, name, outputs):
    return _direct_output(store, name) and any(
        name == place or name.startswith(place + "/") and (store.project / place).is_dir() for place in outputs)


def _write_refusal(store, assignment, name, existing, outputs):
    if not _in_outputs(store, name, outputs):
        return "the assignment does not name the file in `outputs`"
    edit = assignment["work"]["permissions"]["edit"]
    if existing and edit["state"] not in ("requested", "limited"):
        return f"the state of the permission edit is {edit['state']}"
    limit = _refused_file(edit["refused"], name, store.project, new=not existing)
    return f"the request refuses it: {limit}" if limit else None


def _concurrent_writes(store, given, assignment, before, changes):
    """Check coordinator-held sibling receipts against the exact shared file versions."""
    require(type(given) is list, "concurrent_writes: expected a list of coordinator observations")
    verified, alternate, gaps = {}, {}, {}
    for row in given:
        _fields(row, ("receipt", "writes"), (), "concurrent_writes")
        receipt, writes = row["receipt"], row["writes"]
        sibling = _receipt(store, receipt)
        outputs = [place for place in sibling["outputs"] if _direct_output(store, place)]
        require(type(writes) is dict and all(_clean(path) == path and type(pin) is str and SHA256.fullmatch(pin)
                for path, pin in writes.items()), "concurrent_writes.writes: expected a direct path and SHA-256 for each write")
        for path, pin in writes.items():
            if path not in changes:
                continue
            previous = receipt["existing_outputs"].get(path, receipt["files"].get(path))
            reason = (
                "the observation names the assignment under check" if sibling["digest"] == assignment["digest"] else
                "the observation does not match the previous file digest" if previous != before.get(path) else
                _write_refusal(store, sibling, path, previous is not None, outputs)
            )
            if reason:
                gaps.setdefault(path, []).append(reason)
            elif pin != changes[path]:
                gaps.setdefault(path, []).append("the observed sibling digest differs from the current file digest")
                if pin != previous:
                    alternate.setdefault(path, set()).add(sibling["digest"])
            else:
                verified.setdefault(path, set()).add(sibling["digest"])
    return verified, alternate, gaps


def check_delegation(store, value, *, live_current=None, observe_worker=None):
    """Check a return. A trusted host callback supplies separately observed phases and writes."""
    _fields(value, ("receipt", "result"), ("delivery", "review", "worker_checks", "concurrent_writes"), "delegate --check")
    state = store.snapshot()
    effective = resolve(store, state)
    require(effective["harness"], "harness off")
    receipt, result = value["receipt"], value["result"]
    assignment = _receipt(store, receipt)
    handoff = assignment.get("handoff")
    raw, attestation = None, None
    if handoff:
        from .handoffs import chat_span, check_review, current_assignment, delivery, observed_effects

        current = current_assignment(store, state, receipt, _file_digest, live_current=live_current)
        raw, attestation = delivery(store, state, assignment, receipt["files"], value.get("delivery"), _file_digest,
                                    current=current)
    else:
        require(not ({"delivery", "review", "worker_checks"} & value.keys()), "delivery or review requires a handoff. For chat, prepare a chat handoff before dispatch.")
        current = None
    read, stated, written, retained = _result(result, assignment)
    observed_phases, host_writes = "UNVERIFIED", None
    if current:
        checks = value.get("worker_checks")
        require(type(checks) is list and all(type(check) is dict for check in checks),
                "a current return requires the worker's separate reopening report")
        worker = handoff["worker"]
        expected = [_worker_check(store, receipt, current, "start", worker, read)]
        expected.extend(_worker_check(store, receipt, current, "before_effect", worker, read, effect)
                        for effect in written or ())
        details = {"worker_observation", "effect_gate"}
        claims = [{key: item for key, item in check.items() if key not in details} for check in checks]
        require(claims == expected, "worker reports do not match the issued start and exact reported effects")
        if observe_worker is not None:
            observation = observe_worker(store, dict(current), attestation["transport_receipt"])
            if observation is not None:
                _fields(observation, ("phases", "writes"), (), "host worker observation")
                expected_host = [dict(check, worker_observation="HOST_OBSERVED",
                                      effect_gate="HOST_CONTROLLED" if check["effect"] else "NOT_APPLICABLE")
                                 for check in expected]
                require(observation["phases"] == expected_host,
                        "host phases do not match the current issued worker and exact effects")
                require(type(observation["writes"]) is list, "the host must list the independently observed writes")
                observed_phases, host_writes = "HOST_OBSERVED", observation["writes"]
    elif "worker_checks" in value:
        raise ValueError("worker checks require a current coordinator issue")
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

    direct = []
    for place in outputs:
        if _direct_output(store, place):
            direct.append(place)
        else:
            absent("outputs", "the output is no longer a direct project path", id=place)
    outputs = direct

    effects = []

    def effect(path, permission, refusal, allowed, **more):
        effects.append(dict(path=path, permission=permission, state="refused" if refusal else "allowed", reason=refusal or allowed, **more))
        if refusal:
            failed.append(f"{path or 'memory'}: {refusal}")

    earlier = {**receipt["existing_outputs"], **receipt["files"]}
    current_files = {name: _file_digest(store, name) for name in earlier}
    changed = {name: pin for name, pin in current_files.items() if pin != earlier[name]}
    named = {_clean(name) for name in written or ()}
    added = {name: _file_digest(store, name) for place in outputs for name in _output_files(store, place) if name not in earlier}
    changes = {**changed, **added}
    concurrent, alternate, attribution_gaps = _concurrent_writes(
        store, value.get("concurrent_writes", []), assignment, earlier, changes)

    observed, effect_state, review = [], "UNKNOWN", "REQUIRED"
    if attestation:
        delivery_record = value["delivery"]
        if current:
            delivery_record = dict(delivery_record, observed_writes=host_writes)
        observed, conflicts, effect_state = observed_effects(
            store, assignment, delivery_record,
            lambda path: _write_refusal(store, assignment, path, path in earlier, outputs), _file_digest,
            expected_paths=set(written or ()) if current else None)
        failed.extend(conflicts)
    observed_paths = {row["path"] for row in observed}

    for name in dict.fromkeys(written or ()):
        clean = _clean(name)
        if clean is None:
            effect(name, "edit", "the path is out of the project", "")
        else:
            existing = clean in earlier
            refusal = _write_refusal(store, assignment, clean, existing, outputs)
            new = not existing and _in_outputs(store, clean, outputs)
            effect(clean, None if new else "edit", refusal, "a new file that the assignment names in `outputs`" if new else
                   "the assignment names the file in `outputs` and the request asks for a change")
            if new and clean not in added and _file_digest(store, clean) is None:
                absent("written", "the effects; the file is absent, a link or out of the project", id=clean)
    if written is None:
        absent("written", "the effects; the result does not name the written files")
    if attestation and not current:
        for name in sorted(observed_paths - named):
            absent("written", "the effects; the worker observation names a write that the result omits", id=name)

    workspace_changes, sibling_only = [], set()
    for name, pin in changes.items():
        siblings = sorted(concurrent.get(name, set()) | alternate.get(name, set()))
        claimed = name in named or name in observed_paths
        if claimed and not siblings:
            continue
        if claimed:
            state_word = "conflict"
            reason = ("the worker claims a file that a concurrent assignment changed to a different digest" if name in alternate else
                      "the worker and a concurrent assignment claim the same file change")
            failed.append(f"{name}: {reason}")
        elif len(siblings) == 1 and name not in alternate:
            state_word, reason = "concurrent", "the coordinator verified the same file change for a different assignment"
            sibling_only.add(name)
        else:
            state_word = "unattributed"
            reason = ("more than one concurrent assignment claims the file change" if siblings else
                      "the receipt does not identify who changed the file")
            absent("written", f"the effects; {reason}", id=name)
        workspace_changes.append(dict(path=name, state=state_word, reason=reason, sha256=pin,
                                      concurrent_assignments=siblings, **({"observation_gaps": attribution_gaps[name]}
                                                                        if name in attribution_gaps else {})))
    for name in outputs:
        if not (store.project / name).exists():
            absent("outputs", "the outputs; the file is absent", id=name)
    if retained is None:
        absent("retained", "the effects; the result does not name the texts that stay in memory")
    memory = permissions["memory"]["state"]
    asked = request_parts(assignment["request"])[0]
    wanted = _words(". ".join(permissions["memory"]["requested"]))
    requested_dimensions = set()
    if retained and memory in ("requested", "limited"):
        from kb.catalog_ranking import quantities
        from kb.units import UNITS

        dimensions = {dimension for dimension, _, _ in UNITS.values()}
        requested_dimensions = {dimension for dimension in dimensions if set(dimension.split()) <= wanted}
    for kept in retained or ():
        limits = permissions["memory"]["refused"] if memory == "limited" else []
        limit = _refused_object(limits, kept, frozenset({"memory", "memoire"}))
        words, near = _words(kept), {word for row in limits for named in _objects(row) for word in named}
        outside = ({UNITS[symbol][0] for _, symbol, _ in quantities(kept) if symbol in UNITS} - requested_dimensions
                   if requested_dimensions else set())
        if memory in ("requested", "limited") and not limit and (
                outside or words & near - wanted - _words(". ".join(asked))
                or not _subjects(kept) & _subjects(". ".join(asked))):
            reason = (f"the text gives {', '.join(sorted(outside))} while the request names "
                      f"{', '.join(sorted(requested_dimensions))}" if outside else
                      "the words of the text do not show that the request asks to keep it")
            effects.append(dict(path=None, permission="memory", state="not_verified", text=kept, reason=reason))
            absent("retained", "the effects; " + reason, id=shortened(kept, 200))
            continue
        effect(None, "memory", f"the request refuses it: {limit}" if limit else None if memory in ("requested", "limited") else
               f"the state of the permission memory is {memory}", "the request asks to keep a fact", text=kept)
    refused = {row["path"] for row in effects if row["state"] == "refused"}
    refused.update(row["path"] for row in observed if row["permission"] != "allowed")
    edited = (named | observed_paths) & (changed.keys() - refused - concurrent.keys() - alternate.keys())

    instructions = []
    for name, pin in receipt["files"].items():
        now = current_files[name] if name in assignment["inputs"] else policy.get(name)
        seen = read.get(name)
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

    before = receipt.get("rules")
    before = _rules(assignment["instructions"]["items"]) if before is None else before
    now = _rules(recall_page(store, state, assignment["request"])["required"])
    for name in sorted({*before, *now}):
        if before.get(name) != now.get(name):
            reason = ("the owner rule is new after the assignment" if name not in before else
                      "the owner rule is withdrawn or replaced after the assignment" if name not in now else "the owner rule changed after the assignment")
            instructions.append(dict(rule=name, state="changed", reason=reason))
            absent("rules", f"the instructions; {reason}", id=name)

    obligations = []
    for item in assignment["work"]["obligations"]:
        ident, row = item["id"], stated.get(item["id"])
        if row is None:
            answer = "missed", "the result does not name the obligation"
        elif row["state"] == "could_not_apply":
            answer = "could_not_apply", row.get("reason") or "the receiver gives no reason"
        elif not row["evidence"]:
            answer = "not_verified", "the result names no evidence"
        elif any("chat" in proof for proof in row["evidence"]):
            answer = ("verified", "the coordinator's received bytes contain each exact cited span") if all(
                "chat" in proof and chat_span(raw, proof["chat"])
                and ((current is None and "plan" in handoff)
                     or (proof["chat"]["start"], proof["chat"]["end"]) != (0, len(raw)))
                for proof in row["evidence"]) else (
                "not_verified", "a chat evidence span differs, lacks exact received bytes or names the whole issued return")
            if answer[0] != "verified":
                failed.append(f"{ident}: {answer[1]}")
        else:
            pins = [(proof["path"], proof["sha256"], _file_digest(store, proof["path"])) for proof in row["evidence"]]
            differs, unread = [name for name, pin, now in pins if now and now != pin], [name for name, _, now in pins if now is None]
            unchanged = {name for name, _, now in pins if receipt["files"].get(_clean(name) or name) == now}
            concurrent_proof = {name for name, _, _ in pins if _clean(name) in sibling_only}
            no_use = ("the evidence names only unchanged inputs, instructions or concurrent writes; they show no use"
                      if concurrent_proof else "the evidence names only unchanged instructions or inputs; they show no use")
            answer = ("not_verified", f"the digest differs for {', '.join(differs)}") if differs else (
                "not_verified", f"absent, a link or out of the project: {', '.join(unread)}") if unread else (
                "not_verified", no_use) if all(name in unchanged or name in concurrent_proof for name, _, _ in pins) else (
                "verified", "the project holds each named file with the stated digest")
            if differs:
                failed.append(f"{ident}: {answer[1]}")
        if answer[0] != "verified":
            absent("obligations", f"the obligation; {answer[1]}", id=ident)
        obligations.append(dict(id=ident, state=answer[0], reason=answer[1]))
    unknown = [ident for ident in stated if ident not in {item["id"] for item in assignment["work"]["obligations"]}]
    if current and attestation["limits_exceeded"]:
        failed.append("the observed return exceeds the issued time or call budget")
    if attestation:
        if "review" in value:
            review = check_review(store, assignment, attestation, value["review"])
        if current:
            for row in effects:
                path = row["path"]
                if row["state"] != "allowed":
                    continue
                if path is None or observed_phases != "HOST_OBSERVED" or path not in observed_paths:
                    row.update(state="not_verified", reason="required host phase or effect observation is absent")
                    absent("worker_effect_observation", "verification of the named worker's effect", id=path)
        live_state = store.snapshot()
        require(current == current_assignment(store, live_state, receipt, _file_digest, live_current=live_current),
                "assignment authority changed during return verification")
        current_policy = resolve(store, live_state)
        require(current_policy["revision"] == handoff["policy"], "handoff scope changed during return verification")
        if "plan" in handoff:
            require(_file_digest(store, handoff["plan"]["path"]) == handoff["plan"]["sha256"],
                    "handoff scope or plan changed during return verification")
        else:
            require(all(_file_digest(store, name) == pin for name, pin in receipt["files"].items()),
                    "chat input changed during return verification")
    word = "FAIL" if failed else "UNKNOWN" if open_facts else "PASS"
    return dict(flags(word, missing=missing), obligations=obligations, instructions=instructions, effects=effects,
                **({"workspace_changes": workspace_changes} if workspace_changes else {}),
                **({"contradictions": failed} if failed else {}), **({"unknown_obligations": unknown} if unknown else {}),
                **({"delivery": attestation, "effect_observation": effect_state, "observed_writes": observed,
                    "engineering_review": review, "assignment_authority": "CURRENT" if current else "UNVERIFIED",
                    "worker_phase_observation": observed_phases}
                   if attestation else {}),
                scope=("The receipt checks delivery and attributed effects in the named scope. "
                       "The engineering review and owner decision are separate." if attestation else SCOPE),
                authority="NONE")

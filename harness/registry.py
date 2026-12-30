"""Project-local procedure snapshots with compare-and-swap activation."""

import ast
import base64
from contextlib import suppress
import copy
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import warnings
from .checks import check_warning
from .policy import resolve
from .state import digest, encode, require, text
from .worker import STARTED, SYSTEM_LIBRARIES, WORKER, command

# Defaults of one run. The contract fields `timeout_s`, `message_limit` and `output_limit` give another number, and null
# gives no limit.
TIMEOUT_S = 600
MESSAGE_LIMIT = 640 * 1024
OUTPUT_LIMIT = 640 * 1024 * 1024
FAILURE_TEXT = 15_000
# The guard has its own session and reads a pipe that only the launcher holds. The first line is the process group of the
# procedure. The launcher writes a second line at the end of the run. When the launcher ends without it, the pipe closes,
# and the guard kills the group. The guard always removes the folder of the run.
GUARD = 'if read -r group; then read -r end || kill -s KILL -- "-$group"; fi; /bin/rm -rf -- "$1"'
# The procedure starts after the guard knows its process group. A launcher that ends earlier starts nothing.
GATE = 'read -r go && exec /usr/bin/env -i "$@" </dev/null'
THREADS = ("OPENBLAS_NUM_THREADS=1", "OMP_NUM_THREADS=1")


class ProcedureNotRun(OSError):
    """The host did not start the procedure, or a signal ended it. The failure says nothing about the procedure."""


class RunStopped(RuntimeError):
    """A cancellation or another claim ended this run. The failure says nothing about the procedure."""


def kept_text(raw, limit, total=None):
    """The end of a text of the procedure, its size, and what is left out. `raw` can be the end of a text of `total` bytes."""
    total = len(raw) if total is None else total
    shown = raw if limit is None else raw[max(len(raw) - limit, 0):]
    row = dict(text=shown.decode(errors="replace"), bytes_total=total)
    if len(shown) < total:
        row.update(bytes_shown=len(shown), left_out="the start of the text. The contract field message_limit holds the number "
                                                     "of bytes, and null keeps the complete text.")
    return row


def procedure_output(raw, record, limit):
    """Read the JSON object of a procedure. Two values for one field refuse the output, and the record keeps both."""
    duplicates = []

    def collect(pairs):
        values = {}
        for key, value in pairs:
            values.setdefault(key, []).append(value)
        duplicates.extend(dict(field=key, values=rows) for key, rows in values.items() if len(rows) > 1)
        return dict(pairs)

    output = json.loads(raw, object_pairs_hook=collect)
    if duplicates:
        record.update(duplicate_fields=duplicates, rejected_output=kept_text(raw, limit))
        row = duplicates[0]
        raise ValueError(f"duplicate object field {row['field']}: " + " and ".join(map(json.dumps, row["values"])))
    require(isinstance(output, dict), "expected an object from the procedure")
    return output


def host():
    return dict(
        python=sys.version,
        interpreter=sys.executable,
        worker=digest(WORKER.read_bytes()),
        schema=1,
    )


def relative(name, purpose="dependency", suffixes=(".json", ".py")):
    """Return a path inside the project. A refusal names the purpose, the value and the rule. None accepts each suffix."""
    path = Path(text(name, strict=True))
    for broken, rule in (
            (path.is_absolute(), "the path is absolute, and the launcher reads paths relative to the project"),
            (".." in path.parts, "the path leaves the project with .."),
            (any(part.startswith(".") and part != ".." for part in path.parts), "a part of the path is hidden"),
            (path.as_posix() != name, f"the direct form of the path is {path.as_posix()}"),
            (suffixes is not None and path.suffix not in suffixes,
             f"the launcher accepts {' and '.join(suffixes or ())} files only")):
        require(not broken, f"{purpose} {name}: {rule}")
    return path


CONTAINERS = {"object": dict, "list": list}
EXPECTED = {"number": "a finite number", "text": "text", "boolean": "true or false", "object": "an object",
            "list": "a list"}


class Mismatch(ValueError):
    """An input or output that differs from the definition. `place` names it without text of the caller."""

    def __init__(self, message, place, *, missing=False, unknown_unit=False):
        super().__init__(message)
        self.place = place
        self.missing = missing
        self.unknown_unit = unknown_unit


class Refusal(ValueError):
    """The entry ended with an error. `condition` is the last line of its message, or its return code."""

    def __init__(self, message, condition=None):
        super().__init__(message)
        self.condition = condition


class Denied(Refusal):
    """The sandbox denied an effect of the entry. `denied` names the resource, the access, the rule, the program that
    enforces it and the action. `general` is the text without the resource."""

    def __init__(self, message, condition, denied, general):
        super().__init__(message, condition)
        self.denied, self.general = denied, general


WRITES = "a procedure writes no file"
READS = "a procedure reads its staged files, the Python libraries and the system libraries only"
RETURN = "Return the value in the result. The request field output_path writes the result to a project file"
# access: (text with the resource, text without it, rule, action)
DENIALS = dict(
    write=("a write to {}", "a write", WRITES, RETURN),
    open=("access to {}", "access to a file outside the files of the procedure", f"{READS}, and it writes no file",
          "For a read, add a .json or .py file of the project to dependencies, or give the value in the input. For a write, "
          "return the value in the result, and the request field output_path writes it to a project file"),
    network=("access to {}", "access to the network", "a procedure has no network", "Give the value in the input"),
    program=("the start of {}", "the start of another program", "a procedure starts no other process",
             "Calculate the value in the Python files of the procedure, or give it in the input"),
    unknown=("an effect", "an effect", f"{WRITES}, {READS.removeprefix('a procedure ')}, and it has no network and no access to "
             "other processes", "The messages of the procedure do not name the resource. Read them in procedure_messages, and "
             "remove this effect from the procedure"),
)
SYSTEM_DENIAL = re.compile(r"""\[Errno\ (?:1|13)\]\ (?:Operation\ not\ permitted|Permission\ denied)
                           (?::\ (?P<path>b?'(?:\\.|[^'\\])*'|b?"(?:\\.|[^"\\])*"))?""", re.X)
NO_SCRATCH = "No usable temporary directory found in"
# The sandbox denies the connection to the name service, and SQLite opens each file itself. Neither error has the number 1 or 13.
NO_NAME = re.compile(r"(?:\w+\.)*(?:gaierror|herror): \[Errno -?\d+\]")
NO_DATABASE = re.compile(r"(?:\w+\.)*OperationalError: unable to open database(?: file$|: (?P<path>.+))")
PROGRAM_CALLS = {"fork", "forkpty", "fork_exec", "_fork_exec", "posix_spawn", "posix_spawnp", "execv", "execve"}
NETWORK_CALLS = {"socket", "socketpair"}
FRAME = re.compile(r'  File "(?P<file>.*)", line \d+(?:, in (?P<function>.+))?')
CAUSE = "The above exception was the direct cause of the following exception:"
CONTEXT = "During handling of the above exception, another exception occurred:"


def error_chain(rows):
    """Return the rows of the last exception after the rows of each exception that caused it, the first cause first.

    `raise ... from` states a cause, and so does an error that holds the text of the error before it. Another error that the
    procedure raises while it handles a denial is its own refusal."""
    parts, links = [[]], []
    for row in rows:
        if row in (CAUSE, CONTEXT):
            links.append(row)
            parts.append([])
        else:
            parts[-1].append(row)
    chain = [parts.pop()]
    while links and parts[-1] and len(chain[0]) > 1 and chain[0][-2].startswith("  "):
        said = parts[-1][-1].partition(": ")[2]
        if links.pop() != CAUSE and not (said and said in chain[0][-1]):
            break
        chain.insert(0, parts.pop())
    return chain


def called(source, marks):
    """Return the name of the function that a source row of a traceback calls. `marks` is the row of ^ and ~ below it."""
    if marks:
        start, end, column, kept = len(marks) - len(marks.lstrip()), len(marks.rstrip()), 0, ""
        for character in source:
            kept += character if start <= column < end else ""
            column += 2 if unicodedata.east_asian_width(character) in "WF" else 1
        source = kept
    left = re.sub(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*\"""", "", source.strip()).removesuffix(")")
    while (shorter := re.sub(r"\([^()]*\)", "", left)) != left:
        left = shorter
    found = re.search(r"(\w+)\s*\(", left)
    return found[1] if found else None


def last_call(rows):
    """Return (called function, True when a frame stands in socket.py of Python) for the rows of one exception."""
    library = Path(os.__file__).resolve().parent
    frames = [(index, found["file"], found["function"]) for index, row in enumerate(rows) if (found := FRAME.fullmatch(row))]
    if not frames:
        return None, False
    in_library = lambda file, name: Path(os.path.realpath(file)) == library / name
    index, file, function = frames[-1]
    if (function == "_execute_child" and in_library(file, "subprocess.py")
            or function == "_execvpe" and (file == "<frozen os>" or in_library(file, "os.py"))):
        name = "execve"
    else:
        source, marks = (*rows[index + 1:-1], "", "")[:2]
        name = called(source, marks if marks.strip() and set(marks.strip()) <= set("^~") else "")
    return name, any(in_library(file, "socket.py") for _, file, _ in frames)


def denied_path(path, root):
    """Return (access, resource) for a denied path. A text that is no path of a system call raises ValueError."""
    full = Path(os.path.realpath(root / path))
    system = SYSTEM_LIBRARIES.get("linux" if sys.platform.startswith("linux") else sys.platform, ())
    inside = any(full.is_relative_to(os.path.realpath(folder)) for folder in (root, sys.prefix, sys.base_prefix, *system))
    return "write" if inside else "open", str(full.relative_to(root)) if full.is_relative_to(root) else path


def written_path(literal):
    """Read the path of an error text. The system error writes a Python literal. Another text raises ValueError."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # An invalid escape shows a text of the procedure.
            return os.fsdecode(ast.literal_eval(literal))
    except SyntaxError as error:
        raise ValueError("no Python literal") from error


def denied_effect(rows, root):
    """Return (access, resource) of the denial that the rows of one exception state, or None."""
    last = rows[-1] if rows else ""
    if NO_SCRATCH in last:
        return "write", "a temporary file"
    if NO_NAME.match(last):
        return "network", "the network"
    try:
        if found := NO_DATABASE.match(last):
            return denied_path(found["path"], root) if found["path"] else ("open", "a database file of SQLite")
        if not (found := SYSTEM_DENIAL.search(last)):
            return None
        path = found["path"] and written_path(found["path"])
        name, network = last_call(rows)
        if name in PROGRAM_CALLS:
            return "program", path or "another program"
        if path:
            return denied_path(path, root)
    except ValueError:
        return None  # The procedure wrote this text. No system call accepts such a path.
    return ("network", "the network") if network or name in NETWORK_CALLS else ("unknown", None)


def denial(text, root, program):
    """Return the Denied error for messages whose last error is a denial of the operating system or comes from one, or None.

    A PermissionError without an error number is a text of the procedure."""
    chain = error_chain([row for row in text.splitlines() if row.strip()])
    found = next(filter(None, (denied_effect(rows, root) for rows in chain)), None)
    if not found:
        return None
    access, resource = found
    named, general, rule, action = DENIALS[access]
    condition = f"the sandbox denied {named.format(resource)}. Rule: {rule}. {action}."
    return Denied("procedure failed: " + condition, condition,
                  dict(resource=resource, access=access, rule=rule, enforced_by=f"operating system ({program})", action=action),
                  f"procedure failed: the sandbox denied {general}. Rule: {rule}. {action}.")


class StepOutput(ValueError):
    """A step ended without an error, and its result is no JSON object or does not fit."""

    def __init__(self, message, place):
        super().__init__(message)
        self.place = place


def reported(message, place):
    """The launcher replaces a message with other characters by a general one. The place then still names the field."""
    from . import operations

    return message if operations.safe_failure(ValueError(message))["reason"] == message else place


def breaks(character):
    """True for a control character, a line or paragraph separator and half of a surrogate pair."""
    return unicodedata.category(character) in ("Cc", "Cs", "Zl", "Zp")


def line(value, place):
    require(isinstance(value, str) and any(unicodedata.category(character)[0] not in "CZ" for character in value),
            f"{place}: expected text with a visible character")
    require(not any(unicodedata.category(character) == "Cs" for character in value), f"{place}: expected text in Unicode")
    # TODO: the code after this check must handle the missing value
    check_warning(not any(map(breaks, value)), f"{place}: expected text on one line without control characters")


def quoted(value):
    """Return a value of the caller for a message: on one line, and the start with the length of a long one."""
    value = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    start = "".join(character.encode("unicode_escape").decode() if breaks(character) else character
                    for character in value[:60])
    return start if len(value) <= 60 else f"{start}... ({len(value)} characters)"


def dot_path(value, place):
    line(value, place)
    require(all(part.strip() for part in value.split(".")), f"{place}: expected a dot path")


def ordinal(value, place):
    require(type(value) is int and value > 0, f"{place}: expected a positive integer")


def boolean(value, place):
    require(type(value) is bool, f"{place}: expected true or false")


def lines(value, place):
    require(type(value) is list, f"{place}: expected a list of texts")
    for index, item in enumerate(value):
        line(item, f"{place}[{index}]")


def record(value, place, required, optional=()):
    """Check one object. `required` and `optional` map a field to its check."""
    require(type(value) is dict, f"{place}: expected an object")
    fields = dict(required, **dict(optional))
    for name in value:
        if name not in fields:
            raise ValueError(reported(f"{place}: unknown field {name}", f"{place}: unknown field"))
    for name in required:
        require(name in value, f"{place}.{name}: missing field")
    for name, item in value.items():
        fields[name](item, f"{place}.{name}")


def records(value, place, required, optional=(), *, key=None):
    require(type(value) is list, f"{place}: expected a list of objects")
    seen = set()
    for index, item in enumerate(value):
        record(item, f"{place}[{index}]", required, optional)
        if key:
            if item[key] in seen:
                raise ValueError(reported(f"{place}[{index}].{key}: repeated value {item[key]}",
                                          f"{place}[{index}].{key}: repeated value"))
            seen.add(item[key])


def distinct(value, place):
    lines(value, place)
    require(len(set(value)) == len(value), f"{place}: repeated value")


def value_type(value, place):
    require(isinstance(value, str) and value in EXPECTED,
            f"{place}: expected number or text or boolean or object or list")


def quantities(value, place, **optional):
    records(value, place, dict(name=dot_path, type=value_type), dict(optional, unit=line), key="name")
    for index, row in enumerate(value):
        require("unit" not in row or row["type"] == "number", f"{place}[{index}].unit: only a number has a unit")


def reference_revision(value, place):
    (ordinal if type(value) is int else line)(value, place)


def input_object(value, place):
    require(type(value) is dict, f"{place}: expected an object")


def expected_values(value, place):
    require(type(value) is dict and value, f"{place}: expected at least one result field")
    for index, name in enumerate(value):
        dot_path(name, f"{place}[{index}]")


def ordinals(value, place):
    require(type(value) is list, f"{place}: expected a list of revisions")
    for index, item in enumerate(value):
        ordinal(item, f"{place}[{index}]")


def interface_field(value, place):
    record(value, place, dict(revision=ordinal), dict(supports=ordinals))
    require("supports" not in value or value["revision"] in value["supports"],
            f"{place}.supports: add the own revision {value['revision']}")


DEFINITION = dict(
    subject=line, goal=line, method=line, prerequisites=lines, effects=lines, selection=lines,
    steps=lambda value, place: records(value, place, dict(id=line, action=line),
                                       dict(entry=line, inputs=distinct, needs=distinct, outputs=quantities), key="id"),
    inputs=lambda value, place: quantities(value, place, required=boolean),
    outputs=quantities,
    references=lambda value, place: records(value, place, dict(id=line),
                                            dict(revision=reference_revision, locator=line)),
    counterexamples=lambda value, place: records(value, place, dict(input=input_object, reason=line),
                                                 dict(expected=expected_values)),
    interface=interface_field,
)


def definition(contract):
    """Return the checked definition of a contract, or {} for a contract that states none."""
    if "definition" not in contract:
        return {}
    record(contract["definition"], "definition", {}, DEFINITION)
    if "entry" in contract:
        check_steps(contract)
    return contract["definition"]


def check_steps(contract):
    """Check the relations between the steps, the inputs and the files of a contract. A step with `entry` is bound."""
    stated = contract["definition"]
    steps = stated.get("steps", [])
    if not any("entry" in step for step in steps):
        for index, step in enumerate(steps):
            for name in ("inputs", "needs", "outputs"):
                require(name not in step, f"definition.steps[{index}].{name}: this field needs the field entry")
        return
    require("cad_reader" not in contract, "definition.steps: the contract of a CAD reader accepts no step with an entry")
    inputs = [row["name"] for row in stated.get("inputs", [])]
    for index, name in enumerate(inputs):
        require(name.split(".")[0] != "steps",
                f"definition.inputs[{index}].name: the name steps holds the results of the earlier steps")
    files, earlier = [contract["entry"], *contract.get("dependencies", [])], []

    def known(names, allowed, place, problem):
        for index, name in enumerate(names):
            if name not in allowed:
                raise ValueError(reported(f"{place}[{index}]: {name} {problem}", f"{place}[{index}]: the value {problem}"))

    for index, step in enumerate(steps):
        place = f"definition.steps[{index}]"
        require("entry" in step, f"{place}.entry: missing field. Each step has an entry or no step has it")
        require(step["entry"] in files and step["entry"].endswith(".py"),
                f"{place}.entry: expected the entry of the contract or a Python file of its dependencies")
        known(step.get("inputs", []), inputs, f"{place}.inputs", "is no name of definition.inputs")
        known(step.get("needs", []), earlier, f"{place}.needs", "is no earlier step")
        earlier.append(step["id"])
    require(steps[-1]["entry"] == contract["entry"],
            f"definition.steps[{len(steps) - 1}].entry: the last step has the entry of the contract")
    read = {name for step in steps for name in step.get("inputs", [])}
    for index, name in enumerate(inputs):
        # TODO: the code after this check must handle the missing value
        check_warning(covered(name.split("."), read), f"definition.inputs[{index}].name: no step reads this input. Add it to the "
                                                      "inputs of each step that reads it or remove it")


def bound_steps(contract):
    """Return the steps of a contract when each one has its own entry, or []."""
    steps = definition(contract).get("steps", [])
    return steps if steps and "entry" in steps[0] else []


def covered(keys, names):
    """Tell that one of the dot paths `names` is the path of these keys or holds it."""
    return any(keys[:len(parts)] == parts for parts in (name.split(".") for name in names))


# The launcher reads these request fields for the evidence, the purpose, the revision comparison and the scope of a result.
SCOPE_PARTS = ("object", "input_revision", "function", "occurrence", "interface")
LAUNCHER_INPUTS = ("facts", "input_versions", "purpose", "scope", *SCOPE_PARTS)


def unread_fields(contract, data):
    """Return each dot path of a request that no bound step and no check of the launcher reads."""
    if not bound_steps(contract):
        return []  # One file receives the complete request.
    names = {row["name"] for row in definition(contract).get("inputs", [])}
    known = names | set(contract.get("require_input", {})) | set(LAUNCHER_INPUTS)
    found = []

    def walk(value, parents):
        for key, item in value.items():
            keys = [*parents, key]
            if covered(keys, known):
                continue
            if isinstance(item, dict) and any(name.split(".")[:len(keys)] == keys for name in known):
                walk(item, keys)
            else:
                found.append(".".join(keys))

    walk(data, [])
    return found


def locate(data, path):
    """Return the object that holds the last name of a dot path, and that name. The object is None for an absent path."""
    *parents, name = path.split(".")
    for key in parents:
        data = data.get(key) if isinstance(data, dict) else None
    return (data if isinstance(data, dict) and name in data else None), name


def valid(value, kind):
    from . import operations  # noqa: F401  This import gives the path of kb.
    import resource_model

    try:
        if kind == "number" and type(value) is int:
            float(value)  # A procedure calculates with floats. A larger integer has no float.
        return resource_model.valid(value, kind)
    except OverflowError:
        return False


def reading(row, value):
    """Return the value for the worker, or the reason of a refusal and its class: missing, wrong or unknown unit."""
    from . import operations  # noqa: F401
    import resource_model
    import units

    def observed(item):
        try:
            return resource_model.observed("x", kind, unit, {"x": item})
        except OverflowError:
            return "UNKNOWN", None, []

    kind, unit = row["type"], row.get("unit")
    if value is None:
        return None, ("no value", "missing")
    if kind in CONTAINERS:
        return value, None if type(value) is CONTAINERS[kind] else (f"expected {EXPECTED[kind]}", "wrong")
    missing = None
    for item in value if isinstance(value, list) else [value]:
        amount, given = (item.get("value"), item.get("unit")) if isinstance(item, dict) else (item, None)
        if amount is None:
            missing = missing or "no value"
        elif not valid(amount, kind):
            return None, (f"expected {EXPECTED[kind]}", "wrong")
        elif unit is None and given is not None:
            return None, (f"the value has the unit {quoted(given)} and the definition states no unit", "wrong")
        elif unit is not None and given is None:
            missing = missing or f"no unit. Give an object with value and unit. The procedure reads {unit}"
        elif unit is None and isinstance(item, dict) and item.keys() - {"value", "unit"}:
            return None, (f"expected {EXPECTED[kind]} without other fields", "wrong")
        elif observed(item)[0] != "PASS":
            unknown = unit in units.UNITS and not (isinstance(given, str) and given in units.UNITS)
            return None, (f"no conversion from {quoted(given)} to {unit}", "unknown unit" if unknown else "wrong")
    if missing or value == []:
        return None, (missing or "no value", "missing")
    state, confirmed, _ = observed(value)
    if state != "PASS":
        return None, ("two readings differ", "wrong")
    if unit is None:
        return confirmed, None
    return dict(value if isinstance(value, dict) else {}, value=confirmed, unit=unit), None


def check_input(contract, data):
    """Return the input for the worker: each declared quantity in its declared unit. The input of the caller stays."""
    rows, unread = definition(contract).get("inputs", []), unread_fields(contract, data)
    if not rows and not unread:
        return data
    data = copy.deepcopy(data)
    problems = [(f"input {quoted(path)}: no step reads this value. Remove it or stage a procedure that declares it",
                 "definition.inputs: the input holds a value that no step reads", "wrong") for path in unread]
    steps = bound_steps(contract)
    read = {name for step in steps for name in step.get("inputs", [])}
    for index, row in enumerate(rows):
        parent, name = locate(data, row["name"])
        if parent is None and not row.get("required", True):
            continue
        check_warning(parent is None or not steps or covered(row["name"].split("."), read),
                      f"input {quoted(row['name'])}: no step reads this value, so the result does not use it")
        value, problem = reading(row, parent and parent[name])
        if problem:
            problems.append((f"input {row['name']}: {problem[0]}", f"definition.inputs[{index}]: the input does not fit",
                             problem[1]))
        else:
            parent[name] = value
    if problems:
        # A wrong value decides the class. A caller corrects it before a missing value matters.
        raise Mismatch(". ".join(row[0] for row in problems), ". ".join(row[1] for row in problems),
                       missing=all(row[2] == "missing" for row in problems),
                       unknown_unit=any(row[2] == "unknown unit" for row in problems))
    return data


WITHOUT_PURPOSE = "without_purpose"


def purpose_shared(state, revision):
    """True when the stage of this revision passed without the purpose, so the launcher gives the procedure none."""
    return (state.get("calculation_inputs", {}).get(revision) == WITHOUT_PURPOSE
            and not purpose_readers(state["stages"].get(revision) or {}))


def names_purpose(name, blob):
    """True when a file can read the field purpose. A comment and a description text of a Python file read nothing."""
    word = re.compile(r"\bpurpose\b")
    content = base64.b64decode(blob)
    try:
        nodes = list(ast.walk(ast.parse(content))) if name.endswith(".py") else None
    except (SyntaxError, ValueError):
        nodes = None
    if nodes is None:
        return word.search(content.decode("latin-1")) is not None
    described = {id(node.value) for node in nodes if isinstance(node, ast.Expr)}
    for node in nodes:
        if isinstance(node, ast.Constant) and id(node) not in described:
            value = node.value.decode("latin-1") if isinstance(node.value, bytes) else node.value
            if isinstance(value, str) and word.search(value):
                return True
        if "purpose" in (getattr(node, "id", None), getattr(node, "attr", None), getattr(node, "arg", None)):
            return True
    return False


def purpose_readers(snapshot):
    """Return each file of a procedure that can read an undeclared purpose. A bound step gets declared inputs only."""
    if not snapshot or bound_steps(snapshot["contract"]):
        return []
    return [name for name, blob in snapshot["files"].items() if names_purpose(name, blob)]


def purpose_declared(contract):
    """True when the contract names the purpose as an input. The result of the calculation then depends on it."""
    names = [*contract["calculation"]["inputs"], *contract.get("require_input", {}),
             *(row["name"] for row in definition(contract).get("inputs", []))]
    return any(re.search(r"\bpurpose\b", name if isinstance(name, str) else encode(name).decode()) for name in names)


def calculation_input(data):
    """Return the input of a calculation without the purpose. The purpose states the decision that uses the result."""
    return {key: value for key, value in data.items() if key != "purpose"} if isinstance(data, dict) else data


def basis_input(contract, data):
    """Return the input that the procedure reads, with the exact base value of each declared quantity."""
    from . import operations  # noqa: F401  This import gives the path of kb.
    import units

    try:
        data = check_input(contract, data)
    except Mismatch:
        return data
    for row in definition(contract).get("inputs", []):
        parent, name = locate(data, row["name"])
        if parent is not None and row["type"] == "number":
            value = parent[name] if "unit" in row else dict(value=parent[name])
            dimension, exact = units.base(value["value"], row.get("unit"))
            parent[name] = dict(value, value=str(exact), unit=dimension)
    return data


def invoke(snapshot, data):
    """Run one procedure in the sandbox. `snapshot["record"]`, a dictionary of the caller, receives its messages."""
    contract = snapshot["contract"]
    require(
        snapshot["host"] == host(), "host changed, stage and check this procedure again"
    )
    if snapshot.get("without_purpose"):
        data = calculation_input(data)
    data = check_input(contract, data)
    if bound_steps(contract):
        return run_steps(snapshot, data)
    return run_entry(snapshot, contract["entry"], snapshot["files"], data, snapshot.get("record", {}))


def tell(process, line):
    process.stdin.write(f"{line}\n".encode())
    process.stdin.flush()


def run_worker(args, root, out, err, wait):
    """Run `args` in its own process group with the folder `root`, and return the value of wait(process).

    No process of the group and no file of the folder stays after the end of this function or of the launcher."""
    guard = process = None
    pipes = dict(cwd="/", env={}, stdin=subprocess.PIPE, start_new_session=True)
    try:
        try:
            guard = subprocess.Popen(["/bin/sh", "-c", GUARD, "guard", str(root)], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, **pipes)
            process = subprocess.Popen(["/bin/sh", "-c", GATE, "gate", *THREADS, *args], stdout=out, stderr=err,
                                       **dict(pipes, cwd=root))
            tell(guard, process.pid)
            tell(process, "go")
        except OSError as error:
            raise ProcedureNotRun(f"the guard of the run did not start: {error.strerror or error}") from error
        return wait(process)
    finally:
        if process:
            with suppress(ProcessLookupError, PermissionError):  # No process of the group remains.
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            with suppress(OSError):
                process.stdin.close()
        if guard:
            with suppress(OSError):
                tell(guard, "end")
            with suppress(OSError):
                guard.stdin.close()
            guard.wait()


def wait_for(process, out, limit, most, stopped):
    """Return the return code of the process. Raise at the time limit, at the output limit and when stopped() is true."""
    began = asked = time.monotonic()
    while True:
        # Short steps at the start: most procedures end in less than one second.
        left = 0.01 if time.monotonic() - began < 1 else 0.1
        if limit is not None:
            left = min(left, began + limit - time.monotonic())
        with suppress(subprocess.TimeoutExpired):
            return process.wait(max(left, 0))
        now = time.monotonic()
        if limit is not None and now - began >= limit:
            raise TimeoutError(f"The procedure passed the limit of {limit} s. The contract field timeout_s holds another "
                               "limit or null for no limit.")
        check_size(out, most)
        if now - asked >= 0.5:
            if stopped():
                raise RunStopped("job cancelled")
            asked = time.monotonic()


def check_size(out, most):
    size = os.fstat(out.fileno()).st_size
    if most is not None and size > most:
        raise ValueError(f"The procedure wrote {size} bytes to its standard output and passed the limit of {most} bytes. The "
                         "contract field output_limit holds another limit or null for no limit.")


def read_messages(stream, limit):
    """Return (started, end of the messages, size of the messages). The line of the entry runner is no message.

    The launcher reads the start and the last `limit` bytes only."""
    size = stream.seek(0, os.SEEK_END)
    stream.seek(0)
    before, started, _ = stream.read(64 * 1024).partition(STARTED.encode())
    cut = len(before) + len(started) if started else 0
    begin = cut if limit is None else max(size - limit, cut)
    stream.seek(begin)
    end = stream.read()
    if begin == cut and started:
        end = before + end
    return bool(started), end if limit is None else end[max(len(end) - limit, 0):], size - len(started)


def not_started(cause, request_id):
    """The error of a run whose sandbox did not start. A cause with a path stays out of a reply that hides paths."""
    after = ("No line of the procedure ran, and no procedure runs without the sandbox. Another sandbox around the launcher can "
             "be the cause. In a terminal outside it, " + (f"run eng_sk resume {request_id}." if request_id
                                                            else "run the same command again."))
    text = "the sandbox did not start the procedure: "
    return ProcedureNotRun(reported(f"{text}{cause}. {after}", f"{text}the program of the sandbox failed. {after}"))


def run_entry(snapshot, entry, files, data, record):
    """Run one file with these files beside it. `record` receives its messages and the name of its sandbox program.

    `snapshot["stopped"]`, a function of the caller, tells during the run that the run has to end."""
    contract, request_id = snapshot["contract"], snapshot.get("request_id")
    limit, shown = contract.get("timeout_s", TIMEOUT_S), contract.get("message_limit", MESSAGE_LIMIT)
    most, stopped = contract.get("output_limit", OUTPUT_LIMIT), snapshot.get("stopped", lambda: False)
    with tempfile.TemporaryDirectory() as work, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        root = Path(work).resolve()
        for name, blob in files.items():
            path = root / relative(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(base64.b64decode(blob, validate=True))
        request = root / ".request.json"
        request.write_bytes(encode(data))
        try:
            args = command(root)
        except OSError as error:
            raise not_started(error, request_id) from error
        program = Path(args[0]).name
        if not os.access(args[0], os.X_OK):
            raise not_started(f"the program {program} is absent or not executable", request_id)
        args.extend([sys.executable, "-IB", str(WORKER), entry, str(request)])
        try:
            returncode = run_worker(args, root, out, err, lambda process: wait_for(process, out, limit, most, stopped))
        finally:
            started, said, total = read_messages(err, None if shown is None else max(shown, FAILURE_TEXT))
            if total:
                record["procedure_messages"] = kept_text(said, shown, total)
            if started:
                record["isolation"] = program
        if returncode < 0:
            raise ProcedureNotRun(f"signal {-returncode} ended the procedure")
        failure = said[-FAILURE_TEXT:].decode(errors="replace")
        if not started:
            raise not_started(failure.strip() or f"return code {returncode}", request_id)
        if returncode:
            if denied := denial(failure, root, program):
                record["denied"] = denied.denied
                raise denied
            shown_lines = [row.strip() for row in failure.splitlines() if row.strip()]
            raise Refusal("procedure failed: " + failure,
                          shown_lines[-1] if shown_lines else f"return code {returncode}")
        check_size(out, most)
        out.seek(0)
        output = procedure_output(out.read(), record, shown)
        reader = snapshot["contract"].get("cad_reader")
        if reader:
            require(
                set(output) == set(reader["output"]["envelope"])
                and output.get("operation") == reader["operation"]
                and output.get("request_sha256") == digest(data),
                "CAD reader returned a different operation or request",
            )
        if "request_sha256" in output:
            require(
                output["request_sha256"] == digest(data),
                "procedure read a different input",
            )
        return output


STEP_RESULT = ("key", "result", "result_digest", "request_id")


def step_files(snapshot, step):
    """The files that a step can read: its entry and each file that is no entry of another step."""
    entries = {row["entry"] for row in bound_steps(snapshot["contract"])}
    return {name: blob for name, blob in snapshot["files"].items() if name == step["entry"] or name not in entries}


def step_values(contract, step, data):
    """Return {path: value} of the declared inputs in their declared units, or None when one of them does not fit."""
    names = step.get("inputs", [])
    try:
        data = check_input(contract, data)
    except Mismatch:
        # Another input can cause the refusal. This step reads its own inputs only.
        rows = [row for row in definition(contract)["inputs"] if row["name"] in names]
        try:
            data = check_input(dict(definition=dict(inputs=rows)), data)
        except Mismatch:
            return None
    return picked(step, data)


def picked(step, data):
    found = ((path, *locate(data, path)) for path in step.get("inputs", []))
    return {path: parent[name] for path, parent, name in found if parent is not None}


def used_results(step, rows):
    """Return {step ID: result digest} for the steps that this step needs, or None while one of them has no result."""
    used = {name: rows.get(name, {}).get("result_digest") for name in step.get("needs", [])}
    return None if None in used.values() else used


def step_key(project, snapshot, step, values, used):
    """Identify the result of a step by all that the step reads and by the check of its result."""
    files = {name: digest(base64.b64decode(blob)) for name, blob in step_files(snapshot, step).items()}
    return digest([project, snapshot["host"], step["entry"], files, values, step.get("outputs", []), used])


def take_step(row, found, request_id):
    row.update({name: found[name] for name in STEP_RESULT},
               state="verified" if found["request_id"] == request_id else "reused")


def step_rows(project, snapshot, data, stored, request_id=None):
    """Return one row for each bound step before a run. `stored` gives the stored row of a key, or None."""
    contract, rows = snapshot["contract"], {}
    for step in bound_steps(contract):
        row = rows[step["id"]] = dict(id=step["id"], action=step["action"], state="not_started",
                                      inputs=step.get("inputs", []), needs=step.get("needs", []))
        values, used = step_values(contract, step, data), used_results(step, rows)
        found = None if values is None or used is None else stored(step_key(project, snapshot, step, values, used))
        if found:
            take_step(row, found, request_id)
    return list(rows.values())


def run_steps(snapshot, data):
    """Run each bound step alone, in the order of the definition, and return the result of the last one.

    `snapshot["stored"]` gives the stored row of a key, and `snapshot["keep"]` writes the rows before the next step.
    """
    contract, record = snapshot["contract"], snapshot.get("record", {})
    steps, project, request_id = bound_steps(contract), snapshot.get("project"), snapshot.get("request_id")
    stored = snapshot.get("stored", lambda key: None)
    rows = record["steps"] = step_rows(project, snapshot, data, stored, request_id)
    known = {row["id"]: row for row in rows}
    for index, (step, row) in enumerate(zip(steps, rows)):
        if "result" in row:
            continue
        values, used = picked(step, data), used_results(step, known)
        key = step_key(project, snapshot, step, values, used)
        # A step that ran in this request can give the result that a stored row needs.
        found = stored(key)
        if found:
            take_step(row, found, request_id)
        else:
            own = {}
            try:
                output = run_entry(snapshot, step["entry"], step_files(snapshot, step), step_input(values, known, used), own)
                fit_step(contract, step, output, own, last=index == len(steps) - 1)
                row.update(state="verified", key=key, result=output, result_digest=digest(output), request_id=request_id)
            except (ValueError, OSError) as error:
                row["state"] = "failed"
                record["failed_step"] = failed_step(step, error, values, rows, index, request_id)
                raise step_error(index, error, record["failed_step"]) from error
            finally:
                messages = own.pop("procedure_messages", None)
                if messages:
                    record["procedure_messages"] = joined_messages(record.get("procedure_messages"), step["id"], messages)
                record.update(own)
        if index < len(steps) - 1:
            # The caller stores the result of the last step with the result of the procedure.
            snapshot.get("keep", lambda rows: None)(rows)
    return rows[-1]["result"]


def step_input(values, known, used):
    """Put each value at its path. A path inside another declared path stands after it."""
    given = {}
    for path in sorted(values, key=len):
        *parents, name = path.split(".")
        parent = given
        for key in parents:
            parent = parent.setdefault(key, {})
        parent[name] = copy.deepcopy(values[path])
    return dict(given, steps={name: known[name]["result"] for name in used}) if used else given


def fit_step(contract, step, output, record, *, last):
    """Check the result of a step. The result of the last step is the result of the procedure."""
    try:
        check_output(dict(checks=[], definition=dict(outputs=step.get("outputs", []))), output)
        if last:
            for path in contract["checks"]:
                parent, name = locate(output, path)
                require(parent is not None and parent[name] is not None, f"missing result field {path}")
            check_output(contract, output)
    except ValueError:
        record["rejected_output"] = kept_text(encode(output), contract.get("message_limit", MESSAGE_LIMIT))
        raise


def failed_step(step, error, values, rows, index, request_id):
    """State which step failed, its condition, the values that it read and the way to continue."""
    known = {row["id"]: row for row in rows}
    completed = [row["id"] for row in rows if "result" in row]
    message = str(error)
    if isinstance(error, Refusal):
        cause, condition = "refused", error.condition
    elif isinstance(error, OSError):
        cause, condition = "not_run", message
    else:
        cause = "output"
        condition = f"the result is no JSON object: {message}" if isinstance(error, json.JSONDecodeError) else message
    kept = ", ".join(completed)
    if cause == "not_run":
        recovery = "Run: " + shlex.join(["eng_sk", "resume", str(request_id)])
        recovery += (f". It reuses the results of the steps {kept}" if kept else "")
    else:
        inputs = ", ".join(step.get("inputs", []))
        needs = ", ".join(step.get("needs", []))
        source = f"the inputs {inputs}" if inputs else f"the inputs of the steps {needs}" if needs else ""
        recovery = ((f"Correct {source}, or stage and activate" if source else "Stage and activate")
                    + f" a correction of {step['entry']}. Then send a new request ID."
                    + (f" It reuses each completed step whose files, inputs and used results stay equal: {kept}." if kept else ""))
    return dict(
        id=step["id"], action=step["action"], cause=cause, condition=condition,
        evidence=dict(inputs=values, message=message, needs=[
            dict(id=name, request_id=known[name]["request_id"], result_digest=known[name]["result_digest"])
            for name in step.get("needs", [])]),
        recovery=recovery, completed=completed, not_started=[row["id"] for row in rows[index + 1:]])


def step_error(index, error, failure):
    """Return the error of a step in its own class with the ID of the step before its text."""
    message = f"step {failure['id']}: " + (failure["evidence"]["message"])
    if isinstance(error, Refusal):
        if isinstance(error, Denied):
            return Denied(message, error.condition, error.denied, f"step {failure['id']}: {error.general}")
        silent = failure["evidence"]["message"].endswith(": ")
        return Refusal(message + (error.condition if silent else ""), error.condition)
    if isinstance(error, OSError):
        return (TimeoutError if isinstance(error, TimeoutError) else ProcedureNotRun)(message)
    return StepOutput(message, f"definition.steps[{index}]: the result does not fit")


def joined_messages(earlier, ident, messages):
    """Join the messages of the steps of one run, each one after the ID of its step."""
    parts = [row for row in (earlier, messages) if row]
    row = dict(text=(earlier["text"].rstrip("\n") + "\n" if earlier else "") + f"step {ident}: " + messages["text"],
               bytes_total=sum(part["bytes_total"] for part in parts))
    cut = next((part["left_out"] for part in parts if "left_out" in part), None)
    if cut:
        row.update(bytes_shown=sum(part.get("bytes_shown", part["bytes_total"]) for part in parts), left_out=cut)
    return row


def field(record, path):
    for key in text(path, strict=True).split("."):
        record = record[key]
    return record


def check_output(contract, output):
    for key in contract["checks"]:
        require(field(output, key) is not None, f"missing result field {key}")
    for index, row in enumerate(definition(contract).get("outputs", [])):
        parent, name = locate(output, row["name"])
        value, kind, unit = parent and parent[name], row["type"], row.get("unit")
        problem = None
        if value is None:
            problem = "no value"
        elif unit is not None and isinstance(value, dict):
            if value.get("unit") != unit:
                problem = f"the value has the unit {quoted(value.get('unit'))} and the definition states {unit}"
            value = value.get("value")
        if problem is None and not (type(value) is CONTAINERS[kind] if kind in CONTAINERS else valid(value, kind)):
            problem = f"expected {EXPECTED[kind]}"
        if problem:
            raise Mismatch(f"output {row['name']}: {problem}", f"definition.outputs[{index}]: the output does not fit")
    return contract["checks"]


def compare_expected(output, criteria):
    for path, expected in criteria.items():
        actual = field(output, path)
        if isinstance(expected, dict) and set(expected) == {
            "minimum",
            "maximum",
            "source",
        }:
            text(expected["source"])
            require(
                type(actual) in (int, float)
                and expected["minimum"] <= actual <= expected["maximum"],
                f"outside fixture interval at {path}",
            )
        else:
            require(
                encode(actual) == encode(expected), f"unexpected result at {path}"
            )


def check_counterexample(snapshot, index, row):
    """Run one counterexample. The procedure refuses its input, or gives the values that the row expects."""
    place = f"definition.counterexamples[{index}]"
    receipt, after = dict(input_digest=digest(row["input"]), reason=row["reason"]), ""
    try:
        output = invoke(snapshot, row["input"])
    except Denied as error:
        problem, after = "the sandbox stopped the procedure, and the procedure did not refuse the input", ". " + error.general
    except (Mismatch, Refusal) as error:
        if getattr(error, "unknown_unit", False):
            problem = "the input has an unknown unit"
        elif "expected" not in row:
            return dict(receipt, outcome="refused", message=str(error))
        else:
            problem = "the procedure refuses an input that needs a result"
    except ValueError:
        problem = "the procedure ends without an error and without a valid result"
    else:
        if "expected" not in row:
            problem = "the procedure accepts an input that it must refuse"
        else:
            try:
                compare_expected(output, row["expected"])
                return dict(receipt, outcome="as expected")
            except (ValueError, KeyError, TypeError):
                problem = "the result differs from the expected values"
    raise ValueError(reported(f"{place}: {problem}: {row['reason']}{after}", f"{place}: {problem}{after}"))


def interface_break(previous, current, *, own=True):
    """Return (message, place) of the first field that breaks a caller of the previous definition, or None.

    With own=False the previous definition only supports the compared interface revision. An output that is missing in
    the new revision can then belong to another interface revision, so it breaks nothing that is known.
    """
    import resource_model  # noqa: F401
    import units

    after = {row["name"]: row for row in current.get("outputs", [])}
    for index, row in enumerate(previous.get("outputs", [])):
        other = after.get(row["name"])
        if other is None:
            if not own:
                continue
            problem = "missing in the new revision"
        elif other["type"] != row["type"] or other.get("unit") != row.get("unit"):
            problem = "another type or unit in the new revision"
        else:
            continue
        return f"output {row['name']}: {problem}", f"definition.outputs[{index}] of the earlier revision: {problem}"
    before = {row["name"]: row for row in previous.get("inputs", [])}
    for index, row in enumerate(current.get("inputs", [])):
        other = before.get(row["name"])
        required, unit = row.get("required", True), row.get("unit")
        if other is None:
            problem = "new and required" if required else None
        elif other["type"] != row["type"]:
            problem = "another type"
        elif other.get("unit") != unit and (None in (other.get("unit"), unit)
                                            or units.convert(1, other["unit"], unit) is None):
            problem = "another unit without conversion"
        else:
            problem = "required and optional before" if required and not other.get("required", True) else None
        if problem:
            return f"input {row['name']}: {problem}", f"definition.inputs[{index}] of the new revision: {problem}"
    return None


def interface_sources(definitions, revisions):
    """Yield (interface revision, definition, own) for each revision that one of the definitions states or supports.

    The definitions start with the newest one. A definition of the revision itself comes before one that supports it.
    """
    stated = [row for row in definitions if row.get("interface")]
    for revision in sorted(revisions):
        own = next((row for row in stated if row["interface"]["revision"] == revision), None)
        found = own or next((row for row in stated if revision in row["interface"].get("supports", [])), None)
        if found:
            yield revision, found, own is not None


def interface_change(previous, current, *, earlier=(), rollback=False):
    """Compare the interfaces of two contracts. Return None when neither contract states one.

    `earlier` holds the contracts that were active before, the newest one first.
    """
    from . import operations  # noqa: F401

    def stored(contract):
        try:
            return definition(contract)
        except ValueError:
            return {}  # An earlier version stored this definition without a check.

    before, after = stored(previous), stored(current) if rollback else definition(current)
    old, new = before.get("interface"), after.get("interface")
    if old is None and new is None:
        return None
    if new and not rollback:
        definitions = [before, *map(stored, earlier)]
        for revision, source, own in interface_sources(definitions, {new["revision"], *new.get("supports", [])}):
            broken = interface_break(source, after, own=own)
            if broken:
                advice = f"Restore the field or leave out interface revision {revision}"
                raise ValueError(reported(f"{broken[0]}. {advice}", f"{broken[1]}. {advice}"))
    supports = (new or {}).get("supports")
    supported = (old or {}).get("supports")
    return dict(
        previous=old and old["revision"],
        current=new and new["revision"],
        supports=supports,
        dropped=None if None in (supports, supported) else sorted(set(supported) - set(supports)),
    )


def stage(store, contract, *, bundle=None, files=None):
    """Test a contract and store it as an inactive revision. `files` holds the content of each file of a library, by its path.
    It counts as not reviewed. Without it and without `bundle`, the files come from the project."""
    from . import components, operations

    require("cad_reader" not in contract or bundle is not None,
            "CAD reader ownership requires the verified stage-cad entry point")
    with store.transaction() as state:
        policy = resolve(store, state)
        require(policy["harness"], "harness off")
    for key in ("entry", "owner", "source", "role", "operation", "term"):
        text(contract[key])
    operations.validate_investigation_contract(contract)
    stated = definition(contract)

    def require_stage_skills(state):
        operations.route(contract["role"], "local-retrieval", store=store, state=state)
        components.require_reader(store, state, contract["operation"], reviewed=bundle is not None)

    require_stage_skills(state)
    require(
        type(contract["conditions"]) is dict
        and contract["checks"]
        and contract["cases"],
        "supply conditions, checks and regression cases",
    )
    calculation = contract.get("calculation")
    if calculation is not None:
        require(
            type(calculation) is dict
            and calculation.keys() == {
                "access", "deterministic", "inputs", "assumptions", "formula", "result_reference"
            }
            and calculation["access"] == "read-only"
            and calculation["deterministic"] is True
            and type(calculation["inputs"]) is list
            and type(calculation["assumptions"]) in (dict, list)
            and all(type(calculation[key]) is str and calculation[key].strip()
                    for key in ("formula", "result_reference")),
            "calculation reuse requires declared read-only deterministic inputs, assumptions, formula and result reference",
        )
    require(contract["entry"].endswith(".py"), "expected a Python entry point")
    timeout, shown, most = map(contract.get, ("timeout_s", "message_limit", "output_limit"))
    require(timeout is None or type(timeout) in (int, float) and timeout > 0, "timeout_s is a positive number or null")
    require(shown is None or type(shown) is int and shown >= 0, "message_limit is a number of bytes or null")
    require(most is None or type(most) is int and most >= 0, "output_limit is a number of bytes or null")
    given, files = files if bundle is None else bundle, {}
    for name in [contract["entry"], *contract.get("dependencies", [])]:
        if given is not None:
            # The operator's typed compiler supplies a bundle, and harness/library.py files. CLI JSON sets neither.
            relative(name)
            require(name in given, f"missing dependency {name}")
            files[name] = base64.b64encode(given[name]).decode()
            continue
        path = store.project / relative(name)
        require(
            path.resolve() == path and path.is_file(),
            f"missing or indirect dependency {name}",
        )
        files[name] = base64.b64encode(path.read_bytes()).decode()
    snapshot = dict(files=files, contract=contract, host=host())
    revision = digest(snapshot)

    def checked(without_purpose):
        receipts, form = [], dict(snapshot, without_purpose=without_purpose)
        for index, case in enumerate(contract["cases"]):
            require_stage_skills(store.snapshot())
            try:
                record = {}
                output = invoke(dict(form, record=record), case["input"])
                check_output(contract, output)
            except (Mismatch, StepOutput) as error:
                place = f"cases[{index}]"
                raise ValueError(reported(f"{place}: {error}", f"{place}: {error.place}")) from error
            except Denied as error:
                raise ValueError(reported(f"cases[{index}]: {error}", f"cases[{index}]: {error.general}")) from error
            except Refusal as error:
                step = str(error).partition("procedure failed: ")[0]
                raise ValueError(reported(f"cases[{index}]: {step}procedure failed: {error.condition}",
                                          f"cases[{index}]: procedure failed. Its message can hold a path or a private text. Run "
                                          "the file with the input of this case to read it")) from error
            require(case["expected"], "missing regression criteria")
            compare_expected(output, case["expected"])
            receipts.append(
                dict(input_digest=digest(case["input"]), output_digest=digest(output),
                     **({"messages": record["procedure_messages"]} if "procedure_messages" in record else {}))
            )
        return receipts, [check_counterexample(form, index, row)
                          for index, row in enumerate(stated.get("counterexamples", []))]

    undeclared = calculation is not None and "cad_reader" not in contract and not purpose_declared(contract)
    readers = purpose_readers(snapshot) if undeclared else []
    shared = undeclared and not readers
    try:
        receipts, refusals = checked(shared)
    except (ValueError, KeyError, TypeError):
        inputs = [row["input"] for row in (*contract["cases"], *stated.get("counterexamples", []))]
        if not shared or not any("purpose" in row for row in inputs):
            raise
        # A case can need the purpose. Each check then runs with the complete input.
        shared = False
        receipts, refusals = checked(shared)
    with store.transaction() as state:
        require(policy == resolve(store, state), "policy changed during stage")
        require_stage_skills(state)
        state["stages"][revision] = snapshot
        if shared:
            state.setdefault("calculation_inputs", {})[revision] = WITHOUT_PURPOSE
        elif "calculation_inputs" in state:
            state["calculation_inputs"].pop(revision, None)
    receipt = dict(
        revision=revision,
        cases=receipts,
        files={k: digest(base64.b64decode(v)) for k, v in files.items()},
        host=snapshot["host"],
    )
    if calculation is not None:
        receipt["purpose"] = "shared" if shared else "input"
        if readers:
            receipt["purpose_note"] = (f"{' and '.join(readers)} names purpose, and the contract does not. The result serves "
                                       "requests with an equal purpose only. Add purpose to calculation.inputs when the result "
                                       "depends on it. Remove it from the file when it does not.")
    if "definition" in contract:
        from .procedure import statement

        receipt["absent"] = statement(snapshot)["absent"]
    if "counterexamples" in stated:
        receipt["counterexamples"] = refusals
    return with_searches(store, receipt)


def with_searches(store, receipt):
    """Add the stored searches of the session whose result differs now. The stored change stays when this read fails."""
    from . import procedure

    try:
        found = procedure.affected(store, store.snapshot())
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as error:
        found = dict(status="UNKNOWN", reason=str(error))
    return dict(receipt, affected_searches=found) if found else receipt


def snapshot_for(state, op, revision=None):
    revision = revision or state["active"].get(op)
    require(revision and revision not in state["quarantine"], "no eligible procedure")
    snapshot = state["stages"][revision]
    require(
        digest(snapshot) == revision and snapshot["contract"]["operation"] == op,
        "changed procedure manifest",
    )
    require(snapshot["host"] == host(), "incompatible host")
    return revision, snapshot


def activate(
    store, op, revision, previous, reviewer, rollback=False, to_inactive=False
):
    with store.transaction() as state:
        require(resolve(store, state)["harness"], "harness off")
        require(state["active"].get(op) == previous, "stale activation")
        require(revision != previous, "already active")
        require(
            not to_inactive or (rollback and revision is None),
            "invalid inactive rollback",
        )
        if rollback:
            require(previous, "active procedure required")
            _, current = snapshot_for(state, op, previous)
            require(
                text(reviewer) != current["contract"]["owner"],
                "require an independent reviewer",
            )
            last = next(
                (row for row in reversed(state["history"]) if row["operation"] == op),
                None,
            )
            require(
                last and last["revision"] == previous and not last["rollback"],
                "current revision has no activation predecessor",
            )
            require(
                last["previous"] == revision,
                "rollback must restore the activation predecessor",
            )
        if not to_inactive:
            _, snapshot = snapshot_for(state, op, revision)
            require(
                text(reviewer) != snapshot["contract"]["owner"],
                "require an independent reviewer",
            )
        receipt = dict(
            operation=op,
            revision=revision,
            previous=previous,
            reviewer=reviewer,
            rollback=rollback,
            host=host(),
        )
        earlier = [
            state["stages"][row["revision"]]["contract"] for row in reversed(state["history"])
            if row["operation"] == op and row["revision"] in state["stages"]
            and row["revision"] not in state["quarantine"]
        ]
        change = interface_change(
            state["stages"].get(previous, {}).get("contract", {}),
            {} if to_inactive else snapshot["contract"], earlier=earlier, rollback=rollback,
        )
        if change is not None:
            receipt["interface"] = change
        if rollback:
            state["quarantine"].append(previous)
        if to_inactive:
            del state["active"][op]
        else:
            state["active"][op] = revision
        state["history"].append(receipt)
    return with_searches(store, receipt)

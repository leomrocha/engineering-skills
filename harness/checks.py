"""Two functions for each check of the framework: `require` stops the work, `check_warning` names the problem and the work goes on.

`require` belongs to four cases only: a write that would damage or overwrite data, a missing permission of the owner or a
function that the owner turned off, an input that the program cannot read, and a real external error. Each other check calls
`check_warning`."""

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from pathlib import Path
import sys

PACKAGE = Path(__file__).resolve().parents[1]
RAISERS = ("require", "check", "need", "needed", "refuse")
_COLLECTED = ContextVar("collected_warnings", default=None)
_PRINTED = set()        # (place, reason) of each line that this process already gave
_RECORDED = set()       # the places with an event of this process


def require(condition, reason, error=ValueError):
    """Stop the work with the reason when the condition is false."""
    if not condition:
        raise error(reason)


@contextmanager
def collected_warnings():
    """Give the list that receives each warning of the block, for a reply that shows its warnings itself."""
    found = []
    token = _COLLECTED.set(found)
    try:
        yield found
    finally:
        _COLLECTED.reset(token)


def check_warning(condition, reason):
    """Return the truth of the condition. A false condition gives a warning, and the work goes on.

    The error output gets one `WARNING` line with the file, the line and the complete reason, so a JSON reply on the standard
    output stays valid. The log of the bound project gets one `check.warning` event for each place and process."""
    if condition:
        return True
    caller = sys._getframe(1)
    place = _place(caller.f_code.co_filename, caller.f_lineno)
    reason = str(reason)
    found = _COLLECTED.get()
    if found is not None:
        found.append(f"{place}: {reason}")
    if (place, reason) not in _PRINTED:
        _PRINTED.add((place, reason))
        _print(f"WARNING: {place}: {reason}")
    if place not in _RECORDED:
        _RECORDED.add(place)        # before the write, because the event log runs checks too
        _record("check.warning", place, reason, function=_function(caller.f_code))
    return False


def record_stop(error, reason=None):
    """Write one `check.stop` event for an error that a program gives as its final reply. The program gives the reply itself.

    An error that no code raised gets the place of the caller. `reason` replaces the text of the error in the event.
    `permitted` marks a stop of the four cases that its type proves: an `OSError`, also a `PermissionError`, or `Stopped`."""
    trace, place, function = error.__traceback__, "", ""
    if trace is None:
        caller = sys._getframe(1)
        place, function = _place(caller.f_code.co_filename, caller.f_lineno), _function(caller.f_code)
    while trace is not None:
        code = trace.tb_frame.f_code
        found = _place(code.co_filename, trace.tb_lineno)
        # The place is the last line of this package that is no function of RAISERS.
        if not place or "/" in found and code.co_name not in RAISERS:
            place, function = found, _function(code)
        trace = trace.tb_next
    _record("check.stop", place, str(error) if reason is None else reason, error_type=type(error).__name__, function=function,
            permitted=isinstance(error, (OSError, Stopped)))


def _function(code):
    """The name of the function with its classes and outer functions, or an empty text for the module level."""
    return ".".join(part for part in code.co_qualname.split(".") if not part.startswith("<"))


def _place(name, line):
    path = Path(name)
    return f"{path.relative_to(PACKAGE).as_posix() if path.is_relative_to(PACKAGE) else path.name}:{line}"


def _print(line):
    try:
        print(line, file=sys.stderr, flush=True)
    except (OSError, ValueError, AttributeError):
        pass                        # A process without an error output keeps its work and its event.


def _record(kind, place, reason, **fields):
    """Write the event of a warning or a stop. A failure of the log names itself and stops no work."""
    try:
        from . import incidents
        from .state import printable

        store = incidents._bound_store()
        if store is not None:
            incidents.emit(store, kind, place=place, **fields, reason="".join(
                char if printable(char) else char.encode("unicode_escape").decode("ascii") for char in reason))
    except Exception as error:
        _print(f"WARNING: the check of {place} left no event: {type(error).__name__}: {error}")


class Stopped(ValueError):
    """A stop of one of the four cases that a program raises without `require`. `usable` never goes around it."""


FAULTS = (ValueError, KeyError, TypeError, AttributeError, IndexError)


def _final(error):
    """True for a stop of the four cases: `Stopped` or a false `require`, also as the cause of another error."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        trace = error.__traceback__
        while trace is not None and trace.tb_frame.f_code is not require.__code__:
            trace = trace.tb_next
        if trace is not None or isinstance(error, Stopped):
            return True
        error = error.__cause__ or error.__context__
    return False


def usable(check, request):
    """Give (value of the check, gaps). `check` writes nothing and raises for a wrong request.

    The records are the objects in the lists of the request. A gap names the place of the record that stays out, the record and the
    reason. The original error stays for a stop of the four cases, when no list explains it, or when two records only disagree
    with each other."""
    try:
        return check(deepcopy(request)), []
    except FAULTS as error:
        if _final(error):
            raise
        for path in sorted(_lists(request), key=len, reverse=True):
            found = _split(check, request, path)
            if found:
                return found
        raise


def _split(check, request, path):
    rows = _at(request, path)

    def attempt(keep):
        """(value of the check,) for these records, or the error."""
        try:
            return (check(deepcopy(_with(request, path, [rows[number] for number in sorted(keep)]))),)
        except FAULTS as error:
            if _final(error):
                raise
            return error

    def extended(keep, more):
        """keep with each record of more that the check takes. Halves of the list find a few wrong records in few calls."""
        if not more or isinstance(attempt(keep + more), tuple):
            return keep + more
        if len(more) == 1:
            return keep
        half = len(more) // 2
        return extended(extended(keep, more[:half]), more[half:])

    keep, before = extended([], list(range(len(rows)))), None
    while keep != before:                   # a record can need a later one
        before = keep
        keep = extended(keep, [number for number in range(len(rows)) if number not in set(keep)])
    value, gaps = attempt(keep), []
    if not isinstance(value, tuple):
        return None
    for number in sorted(set(range(len(rows))) - set(keep)):
        if isinstance(attempt([number]), tuple):
            return None                     # two records disagree: no program chooses one of them
        error = attempt([*keep, number])
        gaps.append(dict(record=f"{_name(path)}[{number}]", value=rows[number], reason=f"{type(error).__name__}: {error}"))
    return value[0], gaps


def _with(value, path, rows):
    """The value with these rows in the list at the path. The given value stays unchanged."""
    if not path:
        return rows
    copy = value.copy()
    copy[path[0]] = _with(value[path[0]], path[1:], rows)
    return copy


def _lists(value, path=()):
    """The path of each list that holds an object, and of each list in a field of the request that holds wrong records only."""
    if isinstance(value, list) and value and (any(isinstance(row, dict) for row in value)
                                              or not any(isinstance(key, int) for key in path)):
        yield path
    for key, row in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
        yield from _lists(row, (*path, key))


def _at(value, path):
    for key in path:
        value = value[key]
    return value


def _name(path):
    return "".join(f"[{key}]" if isinstance(key, int) else f".{key}" for key in path).lstrip(".")


DONE = ("pass", "complete", "completed", "verified", "ready")


def marked(value, gaps):
    """The reply with its gaps. A word of DONE at the top becomes UNKNOWN, because a record that stays out can change it."""
    if not gaps:
        return value
    reply = dict(value) if isinstance(value, dict) else dict(value=value)
    for key in ("result", "status", "outcome"):
        if str(reply.get(key)).casefold() in DONE:
            reply[key] = "UNKNOWN"
    return dict(reply, information="INCOMPLETE", missing=[
        dict(field=gap["record"], reason=gap["reason"], affects="each conclusion and status of this reply that this record can change") for gap in gaps])

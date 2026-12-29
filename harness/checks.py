"""Two functions for each check of the framework: `require` stops the work, `check_warning` names the problem and the work goes on.

`require` belongs to four cases only: a write that would damage or overwrite data, a missing permission of the owner or a
function that the owner turned off, an input that the program cannot read, and a real external error. Each other check calls
`check_warning`."""

from contextlib import contextmanager
from contextvars import ContextVar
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
        _record("check.warning", place, reason)
    return False


def record_stop(error):
    """Write one `check.stop` event for an error that a program gives as its final reply. The program gives the reply itself."""
    trace, place = error.__traceback__, ""
    while trace is not None:
        code = trace.tb_frame.f_code
        found = _place(code.co_filename, trace.tb_lineno)
        # The place is the last line of this package that is no function of RAISERS.
        if not place or "/" in found and code.co_name not in RAISERS:
            place = found
        trace = trace.tb_next
    _record("check.stop", place, str(error), error_type=type(error).__name__)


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

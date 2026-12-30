"""The functions of harness/checks.py for the programs of kb/, which also run in a folder without the programs of harness/."""

from contextlib import nullcontext
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

try:
    from harness.checks import check_warning, collected_warnings, marked, record_stop, usable
except ImportError:
    def usable(check, request):
        return check(request), []

    def marked(value, gaps):
        return value

    def check_warning(condition, reason):
        """Return the truth of the condition, and print a warning for a false one. This folder holds no log to write."""
        if not condition:
            print(f'WARNING: {reason}', file=sys.stderr, flush=True)
        return bool(condition)

    def collected_warnings():
        return nullcontext([])

    def record_stop(error, reason=None):
        """This folder holds no log to write."""

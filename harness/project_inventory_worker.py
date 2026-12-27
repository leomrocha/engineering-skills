"""Receive a local prompt refresh ticket and the inherited project lock."""

import json
import os
from pathlib import Path
import signal
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness import project_inventory as inventory
from harness.state import Store, require, unique_object


def main():
    raw = os.environ.pop(inventory._AUTO_TICKET, None)
    if raw is None or len(sys.argv) != 2:
        return 2
    try:
        ticket = json.loads(raw, object_pairs_hook=unique_object)
        require(type(ticket) is dict and ticket.keys() == {"actor", "project", "session", "permission", "deadline"}
                and type(ticket["deadline"]) in (int, float), "invalid inventory worker ticket")
        remaining = ticket["deadline"] - time.monotonic()
        require(0 < remaining <= 30, "expired inventory worker ticket")
        fd = int(sys.argv[1])
        require(fd >= 3, "invalid inventory worker descriptor")
        with os.fdopen(fd, "rb") as lease:
            signal.signal(signal.SIGALRM, signal.SIG_DFL)
            # Leave a short exit margin for the bounded Git subprocess cleanup.
            signal.setitimer(signal.ITIMER_REAL, remaining + .25)
            store = Store(session=ticket["session"])
            inventory._automatic_worker(store)
            inventory._run_automatic_refresh(store, ticket=ticket, fd=lease.fileno())
    except (OSError, ValueError, KeyError, TypeError):
        return 2
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

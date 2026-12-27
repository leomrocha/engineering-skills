"""Run the engineering launcher from a source or bound runtime."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.cli import main

if __name__ == "__main__":
    import os
    fd = os.environ.pop("ENGINEERING_SKILLS_DREAMON_FD", "")
    if fd:
        from harness.dreamon_assistance import inherited_host
        with inherited_host(fd) as host:
            raise SystemExit(main(dreamon_host=host))
    raise SystemExit(main())

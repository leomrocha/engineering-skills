#!/usr/bin/env python3
"""Bind this project's skills to code from the operator-selected runtime."""
import argparse
from pathlib import Path
import subprocess
import sys


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path.cwd())
    parser.add_argument('--runtime', type=Path, required=True)
    args = parser.parse_args()
    root = args.runtime.resolve()
    script = root / 'installers/multiclient/adapter/bind_runtime.py'
    if script.resolve() != script or not script.is_file():
        parser.error('selected runtime lacks the code-only project binder')
    sys.exit(subprocess.call([sys.executable, '-B', script, '--runtime', root, '--project', args.project]))

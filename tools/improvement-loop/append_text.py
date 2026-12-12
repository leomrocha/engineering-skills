"""Append the text of standard input to FILE. Usage: uv run python -B TOOLS/append_text.py FILE < TEXT"""
from pathlib import Path
import sys

path = Path(sys.argv[1])
path.parent.mkdir(parents=True, exist_ok=True)
with open(path, 'a', encoding='utf-8') as handle:
    handle.write(sys.stdin.read())
print('appended')

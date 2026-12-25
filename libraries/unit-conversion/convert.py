"""Convert one value to another unit with the table of kb/units.py."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'kb'))
import units  # noqa: E402

given = json.loads(Path(sys.argv[1]).read_bytes())
found = units.convert(given['value'], given['unit'], given['target'], given.get('difference', False))
if found is None:
    raise SystemExit(f"no conversion from {given['unit']} to {given['target']}")
value = units.plain(found)
if value is None:
    raise SystemExit('the converted value is too large for a number')
print(json.dumps({'value': value, 'unit': given['target'], 'exact': str(found)}))

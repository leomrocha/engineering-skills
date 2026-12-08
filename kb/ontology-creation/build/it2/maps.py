"""Build span-to-passage maps for every source. Output: S/it2/maps/SID.json and S/it2/spans/SID.json."""
import json, re, sqlite3, sys
from common import *
db = sqlite3.connect(sys.argv[1])
reg = register()
(S / 'it2/maps').mkdir(exist_ok=True); (S / 'it2/spans').mkdir(exist_ok=True)
PDF_SECTION = {'S024': lambda loc: (('3.' + m.group(1)) if (m := re.match(r'\s*Step (\d)\.', loc)) else (re.match(r'\s*(\d(\.\d)?)', loc).group(1))),
               'S025': lambda loc: re.match(r'(\d(\.\d)?)', loc).group(1),
               'S026': lambda loc: re.match(r'(\d(\.\d)?)', loc).group(1),
               'S030': lambda loc: re.match(r'(\d+(\.\d+)?)', loc).group(1)}
for sid in sorted(reg):
    spans = run(['kb/passages.py', 'cut'] + source_args(sid, reg))
    json.dump(spans, open(S / f'it2/spans/{sid}.json', 'w'))
    m = {}
    if sid in PDF_TEXT:
        for s in spans:
            if s['locator'] == '(front matter)':
                continue
            pid = f'psg:{sid}:' + PDF_SECTION[sid](s['locator'])
            m[s['locator']] = pid
    elif fmt(sid, reg[sid]['file']) == 'rdf':
        known = {r[0] for r in db.execute("SELECT passage_id FROM source_passage WHERE passage_id LIKE ?", (f'psg:{sid}:%',))}
        for s in spans:
            pid = f"psg:{sid}:{s['anchor']}"
            if pid in known:
                m[s['anchor']] = pid
    else:
        rows = dict(db.execute("SELECT ordinal,passage_id FROM source_passage WHERE passage_id LIKE ? AND ordinal<100000", (f'psg:{sid}:%',)))
        for s in spans:
            if s['ordinal'] in rows:
                m[s['anchor'] or s['locator']] = rows[s['ordinal']]
    json.dump(m, open(S / f'it2/maps/{sid}.json', 'w'), indent=0)
    print(sid, len(spans), len(m))

"""Helpers of the iteration 2 build. The helpers read SOURCE_DIR and WORK_DIR (paths.py)."""
import json, re, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import REPO, SOURCE_DIR as SRC, WORK_DIR as S, AS_OF, connect  # noqa: E402
TEXT = S / 'text'

def register():
    out = {}
    for line in (SRC / 'REGISTER.md').read_text().splitlines():
        m = re.match(r'\| (S\d{3}) \| `([^`]+)` \| ([^|]+) \|', line)
        if m:
            out[m.group(1)] = dict(file=SRC / m.group(2), title=m.group(3).strip())
    return out

# Text representations of the PDF sources (local files outside the repository), with the heading pattern.
PDF_TEXT = {
    'S024': (TEXT / 'ontology101.txt', r'^\s*([0-9](\.[0-9])?|Step [0-9]\.)\s+[A-Z]'),
    'S025': (TEXT / 'methontology-1997.ocr.txt', r'^(1\. Introduction|2\. Ontology Development|3\. Ontology Life|4\. METHONTOLOGY|4\.\d\.? [A-Z]|5\. Conclusion)'),
    'S026': (TEXT / 'gruninger-fox-1995.ocr.txt', r'^(\d(\.\d)?) +[A-Z]'),
    'S030': (TEXT / 'bfo2.txt', r'^(\d+\.\d+|[1-4]) +[A-Z‘]'),
}

def fmt(sid, path):
    if sid in PDF_TEXT:
        return 'text'
    suffix = Path(path).suffix
    return {'.html': 'html', '.md': 'markdown', '.owl': 'rdf'}[suffix]

def run(args, stdin=None):
    r = subprocess.run([sys.executable, '-B'] + [str(a) for a in args], cwd=REPO, capture_output=True, text=True, input=stdin)
    if r.returncode != 0:
        raise RuntimeError(f'{args}: {r.stderr[-2000:]}')
    return json.loads(r.stdout) if r.stdout.strip() else None

def source_args(sid, reg):
    if sid in PDF_TEXT:
        path, heading = PDF_TEXT[sid]
        args = [path, '--format', 'text']
        if heading:
            args += ['--heading', heading]
        return args
    path = reg[sid]['file']
    return [path, '--format', fmt(sid, path)]

"""Render one Markdown engineering record from a local JSON input."""
import argparse
import json
from pathlib import Path
from string import Template

directory = Path(__file__).resolve().parent/'templates'
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('template',choices=sorted(f.stem for f in directory.glob('*.md')))
p.add_argument('record',type=Path)
args=p.parse_args()
fields=json.loads(args.record.read_text())
if fields['classification'] not in ('observed fact','source claim','assumption','calculation','proposition','owner decision','executed action'):
    p.error('unknown evidence class')
print(Template((directory/(args.template+'.md')).read_text()).substitute(fields),end='')

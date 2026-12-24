"""Jekyll source of a run below public/, made from the public projection only.

public/ mirrors docs/benchmarks/runs/<run name>/. The export step (export.py) copies it after its checks.
"""
import json

from ..model import PUBLIC
from ..renderer import Renderer
from ..statistics import comparison_csv
from . import pages
from .doc import Link, source
from .view import collect

NAMES = {'index': 'index.html', 'comparison': 'comparison.html', 'failures': 'failures.html', 'system': 'system.html',
         'methodology': 'methodology.html', 'metrics': 'metrics.html', 'cases': 'cases.html',
         'reproduce': 'reproduction.html', 'bibliography': 'bibliography.html', 'kb': 'kb.html'}


def site_path(name):
    return f'/benchmarks/runs/{name}/'


def lines(rows):
    return ''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n' for row in rows)


class Site(Renderer):
    id, order = 'site', 101

    def render(self, run):
        view = collect(run, public=True)
        built, drawings = pages.build(view)
        base = site_path(view['name'])
        names = {key: name for key, name in NAMES.items() if key in built}
        navigation = [Link('All benchmarks', site='/benchmarks/'),
                      *(Link(pages.TITLES[key], key) for key in names)]
        data = dict(run=view['name'], info=view['info'], revision=view['revision'], options=view['options'],
                    system=view['system'], coverage=view['coverage'], definitions=view['definitions'],
                    method=view['method'], aggregates=view['aggregates'], reliability=view['reliability'],
                    efficiency=view['efficiency'], comparisons=view['comparisons'], excluded=view['excluded'],
                    knowledge=view['kb'])
        files = {'comparisons.csv': comparison_csv(view['comparisons']),
                 'metrics.json': json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1) + '\n',
                 'cases.jsonl': lines(view['cases']), 'attempts.jsonl': lines(view['attempts']),
                 'observations.jsonl': lines(view['observations']), 'failures.jsonl': lines(view['failures'])}
        built['index'].heading('Data of this run')
        built['index'].items([Link(name, file=name) for name in files])
        for key, name in names.items():
            permalink = base if key == 'index' else base + name.removesuffix('.html') + '/'
            files[name] = source(built[key], permalink, base, self.links(names), navigation)
        files.update({f'charts/{name}': svg for name, svg in drawings.items()})
        return {f'{PUBLIC}/{name}': text for name, text in files.items()}

    @staticmethod
    def links(names):
        """Page key to the permalink below the base of the run."""
        return {key: '' if key == 'index' else name.removesuffix('.html') + '/' for key, name in names.items()}


RENDERERS = [Site()]

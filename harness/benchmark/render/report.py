"""Markdown report of a run with its SVG charts. It reads the saved run only and replaces the pages of the text renderer."""
from ..renderer import Renderer
from ..text_pages import DISCLOSURE
from . import pages
from .doc import markdown
from .view import collect

FILES = {'index': 'README.md', 'comparison': 'comparison.md', 'failures': 'failures.md', 'system': 'system.md',
         'methodology': 'methodology.md', 'metrics': 'metrics.md', 'cases': 'cases.md', 'reproduce': 'reproduce.md',
         'bibliography': 'sources.md', 'kb': 'kb/summary.md'}


class Report(Renderer):
    id, order = 'report', 100

    def render(self, run):
        view = collect(run)
        built, drawings = pages.build(view)
        files = dict(FILES)
        if 'kb' not in built:
            del files['kb']
        # BIBLIOGRAPHY.md is a file of the runner and has no anchor per source, so sources.md holds the anchors
        output = {name: markdown(built[key], files) for key, name in files.items() if key != 'kb'}
        output.update({f'charts/{name}': svg for name, svg in drawings.items()})
        if 'kb' in files:
            from ..kb import summary

            text = summary(view['kb'])
            title, _, rest = text.partition('\n')
            output[files['kb']] = f'{title}\n\n{DISCLOSURE}\n{rest}'
        return output


RENDERERS = [Report()]

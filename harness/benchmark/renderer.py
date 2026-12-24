"""Interface of the renderers, their discovery and the read-only view of a saved run directory."""
import importlib
import json
from pathlib import Path
import pkgutil

from .model import RUN_FILES, Attempt, Failure, Observation, need


class Run:
    """Read-only view of a run directory. A renderer uses this view and never starts benchmark work."""

    def __init__(self, folder):
        self.folder = Path(folder)
        need((self.folder / RUN_FILES['run']).is_file(), f'no run.json in {self.folder.name}')

    def path(self, name):
        return self.folder / RUN_FILES[name]

    def json(self, name):
        """Content of run, system, plan, metrics, sources or kb_statistics. None when the file is absent."""
        path = self.path(name)
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None

    def lines(self, name):
        path = self.path(name)
        if not path.is_file():
            return []
        with path.open(encoding='utf-8') as stream:
            return [json.loads(line) for line in stream if line.strip()]

    @property
    def cases(self):
        """Dicts: suite, digest, variants and case (the fields of model.Case)."""
        return self.lines('cases')

    @property
    def attempts(self):
        return [Attempt.from_json(item) for item in self.lines('attempts')]

    @property
    def observations(self):
        return [Observation.from_json(item) for item in self.lines('observations')]

    @property
    def failures(self):
        return [Failure.from_json(item) for item in self.lines('failures')]


class Renderer:
    """Base class. A module of harness/benchmark/render/ defines RENDERERS = [MyRenderer()].

    render reads the Run view and returns {relative path: text or bytes}. The runner writes the files, refuses a path
    outside the run directory and refuses the name of a file that the runner owns (model.RUN_FILES). The result
    depends only on the run directory: no clock, no random number, no network.
    """
    id = ''
    order = 100                  # a later renderer replaces a page of an earlier one

    def render(self, run):
        raise NotImplementedError


def discover():
    """Return (renderers in order, problems by module name)."""
    renderers, problems = [], {}
    package = importlib.import_module('harness.benchmark.render')
    for item in pkgutil.iter_modules(package.__path__):
        try:
            renderers += getattr(importlib.import_module(f'harness.benchmark.render.{item.name}'), 'RENDERERS', ())
        except Exception as error:  # one faulty renderer leaves the other pages usable
            problems[item.name] = f'{type(error).__name__}: {error}'
    return sorted(renderers, key=lambda item: (item.order, item.id)), problems

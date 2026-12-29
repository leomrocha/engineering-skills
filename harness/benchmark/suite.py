"""Interface of a benchmark suite, discovery of the suites and loading of case files."""
import importlib
import importlib.util
import json
from pathlib import Path
import pkgutil
import sys

from ..checks import check_warning
from .model import Case, Comparison, Metric, Score, Variant, ident, need

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / 'benchmarks/cases'
METRICS = Path(__file__).resolve().parent / 'metrics'


class Suite:
    """Base class of a suite. A suite module of harness/benchmark/suites/ defines SUITES = [MySuite()].

    Each attempt runs in its own process: setup, warm-ups, run. A second process then calls score and cleanup. The
    scorer therefore sees the saved output and the attempt folder, and no memory of the run. The state that setup
    returns stays in the first process. The runner calls prepare one time for each case, before the timed work.
    """
    id = ''
    title = ''
    question = ''
    version = 1                  # raise it when run or score changes: saved runs then compare with a warning
    variants = ()                # Variant records
    comparisons = ()             # Comparison records
    metrics = ()                 # Metric records that only this suite uses
    repetitions = None           # {'standard': 5}: a suite value for a profile; the command option wins
    warmups = None               # the same for the warm-up runs
    parallel_safe = True         # false: the runner starts no other attempt at the same time

    def cases(self, profile):
        """List of the Case records of the profile. The seed never changes the list."""
        raise NotImplementedError

    def variants_of(self, case):
        """Variants that apply to the case."""
        return list(self.variants)

    def prerequisites(self, case, variant):
        """List of texts. Each text names one absent prerequisite. An empty list means that the attempt can run.
        This check starts no work, loads no model and writes nothing."""
        return []

    def excluded(self, case, variant):
        """Reason that leaves the combination out by a declared rule, or an empty text."""
        return ''

    def prepare(self, ctx, case):
        """Build shared input one time in ctx.shared. The runner records the time as preparation."""

    def setup(self, ctx, case, variant):
        """Build the state of one attempt. The runner records the time as time.setup."""

    def run(self, ctx, case, variant, state):
        """Do the task and return a JSON value. The runner times this call. Never read case.expected here."""
        raise NotImplementedError

    def score(self, ctx, case, variant, output):
        """Compare the output with case.expected and return a Score. This call has its own process."""
        raise NotImplementedError

    def cleanup(self, ctx, case, variant):
        """Release what the suite created outside ctx.folder. The runner deletes ctx.folder."""


def load_cases(name, folder=None):
    """Case records of the files benchmarks/cases/NAME/*.json. Each file holds one case object or a list of them."""
    cases = []
    for path in sorted((Path(folder) if folder else CASES / name).glob('*.json')):
        value = json.loads(path.read_text(encoding='utf-8'))
        for item in value if isinstance(value, list) else [value]:
            try:
                cases.append(Case.from_json(item))
            except (TypeError, ValueError) as error:
                # TODO: the code after this check must handle the missing value
                check_warning(False, f'{path.name}: {error}')
    return cases


def load_metrics(path):
    """Metric records of a JSON file: a list of objects with the fields of model.Metric."""
    return [Metric.from_json(item) for item in json.loads(Path(path).read_text(encoding='utf-8'))]


def check(suite):
    """Refuse a suite whose declaration is not usable."""
    ident(suite.id, 'suite id')
    need(suite.title.strip() and suite.question.strip(), f'{suite.id}: title and question are mandatory')
    names = [variant.id for variant in suite.variants]
    need(names and len(set(names)) == len(names), f'{suite.id}: declare variants with different identifiers')
    need(all(isinstance(item, Variant) for item in suite.variants), f'{suite.id}: variants are Variant records')
    need(all(isinstance(item, Metric) for item in suite.metrics), f'{suite.id}: metrics are Metric records')
    for item in suite.comparisons:
        need(isinstance(item, Comparison), f'{suite.id}: comparisons are Comparison records')
        need({item.baseline, item.candidate} <= set(names), f'{suite.id}: {item.id} names an unknown variant')


def cases_of(suite, profile):
    cases = [case for case in suite.cases(profile) if profile in case.profiles]
    if getattr(suite, 'private', False):
        for case in cases:
            case.cohort = 'private'
    seen = [case.id for case in cases]
    need(len(set(seen)) == len(seen), f'{suite.id}: two cases have one identifier')
    return cases


def load(module):
    """Import a suite module by name, or by path for a private suite file."""
    if not module.endswith('.py'):
        return importlib.import_module(module)
    spec = importlib.util.spec_from_file_location(f'benchmark_extension_{Path(module).stem}', module)
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


def discover(extensions=()):
    """Load each suite module. Return (suites by id, problems by module name).

    A module that does not load becomes a problem with its reason. The other suites stay usable. extensions names
    folders with private suite modules; the runner sets the cohort private for their cases.
    """
    suites, problems = {}, {}
    package = importlib.import_module('harness.benchmark.suites')
    found = [(item.name, None) for item in pkgutil.iter_modules(package.__path__)]
    for folder in extensions:
        found += [(path.stem, path) for path in sorted(Path(folder).resolve().glob('*.py')) if not path.stem.startswith('_')]
    for name, path in found:
        try:
            module = load(str(path) if path else f'harness.benchmark.suites.{name}')
            for suite in getattr(module, 'SUITES', ()):
                check(suite)
                need(suite.id not in suites, f'suite {suite.id} exists two times')
                suite.module = str(path) if path else f'harness.benchmark.suites.{name}'
                suite.private = bool(path)
                suites[suite.id] = suite
        except Exception as error:  # one faulty module leaves the other suites usable
            problems[name] = f'{type(error).__name__}: {error}'
    return suites, problems


__all__ = ['CASES', 'METRICS', 'ROOT', 'Case', 'Comparison', 'Metric', 'Score', 'Suite', 'Variant', 'cases_of',
           'check', 'discover', 'load_cases', 'load_metrics']

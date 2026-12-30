"""Call of kb/kb_stats.py: the command eng_sk kb-stats and the statistics files of a run."""
import importlib
import sys

from harness.checks import record_stop
from .model import RUN_FILES
from .suite import ROOT


def module():
    if not (ROOT / 'kb/kb_stats.py').is_file():
        raise ValueError('kb/kb_stats.py is absent from this installation; install a package version that holds it')
    for entry in (str(ROOT), str(ROOT / 'kb')):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    return importlib.import_module('kb_stats')


def main(argv):
    try:
        return module().main(argv)
    except (ImportError, ValueError) as error:
        record_stop(error)
        print(f'eng_sk kb-stats: {error}', file=sys.stderr)
        return 2


def collect(folder, mode='fast'):
    """Write kb/statistics.json and kb/collections.csv. Return one text for run.json. The timed work is over."""
    from .runner import Clean, write

    try:
        stats = module()
        value = Clean(folder)(stats.collect(mode=mode))      # no private path enters the run
        write(folder / RUN_FILES['kb_statistics'], stats.encoded(value))
        write(folder / RUN_FILES['kb_collections'], stats.collections_csv(value))
        states = [row['state'] for row in value['collections']]
        return f'mode {mode}, {len(states)} collections, {states.count("complete")} complete'
    except Exception as error:  # the statistics never remove the result of the benchmark
        return f'not available: {type(error).__name__}: {error}'


def summary(value):
    try:
        return module().markdown(value)
    except (ImportError, ValueError) as error:
        return f'# Knowledge base statistics\n\nNo summary: {error}. Read statistics.json.\n'

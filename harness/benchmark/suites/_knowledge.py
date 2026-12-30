"""Shared parts of the knowledge suites: case records, metrics, new databases with invented rows and the page reader.

This module defines no suite. A database that build_statements or build_facts writes is new and lies in a folder of the
run. A reader opens it with mode=ro.
"""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

from harness.benchmark.model import Case, Failure, Metric, Observation, Score
from harness.benchmark.suite import ROOT
from kb.database import open_database

SOURCE = dict(title='Invented data of the project authors', license='project license', revision='1')
ALL, FIXED, FULL = ['quick', 'standard', 'full'], ['standard', 'full'], ['full']
MODEL = 'multilingual-small'          # name in kb/vector-models.json
BIAS = 'the project authors wrote the data and the expected answers'


def paths():
    """Put the module folders of the product on the import path."""
    for folder in ('', 'kb', 'benchmarks', 'tests'):
        if str(ROOT / folder) not in sys.path:
            sys.path.insert(0, str(ROOT / folder))


def case(ident, title, purpose, task, input, expected, scoring, reason, **fields):
    return Case(**{**dict(id=ident, title=title, purpose=purpose, task=task, input=input, expected=expected,
                          scoring=scoring, reason=reason, source=dict(SOURCE), known_bias=BIAS, profiles=FIXED), **fields})


def metric(ident, title, question, unit, kind, direction, formula, numerator='the value', denominator='not applicable',
           point='scorer of the suite', scope='one attempt', resolution='1', bias=BIAS, source=''):
    return Metric(id=ident, title=title, question=question, unit=unit, kind=kind, direction=direction,
                  collection_point=point, estimator='median over repetitions; mean for a share or a score', scope=scope,
                  formula=formula, numerator=numerator, denominator=denominator, resolution=resolution,
                  uncertainty='none for one attempt; the repetitions show the variation',
                  missing_data='null with the reason', known_bias=bias, source=source)


def rate(ident, numerator, denominator, method=''):
    """Observation of a share with its counters. A denominator of 0 gives an unavailable value."""
    if not denominator:
        return Observation(ident, None, 'unavailable', 'the denominator is 0', numerator=numerator, denominator=0)
    return Observation(ident, numerator / denominator, 'computed', numerator=numerator, denominator=denominator, method=method)


def verdict(checks, observations=(), partial=False):
    """Score of a list of (name, passed, expected, observed). Each check that fails is one failure record."""
    failures = [Failure('wrong-result', f'{name}: the result differs from the expected answer.', severity='high',
                        expected=expected, observed=observed) for name, passed, expected, observed in checks if not passed]
    good = len(checks) - len(failures)
    outcome = 'correct' if checks and not failures else 'partial' if partial and good else 'wrong'
    return Score(outcome == 'correct', outcome, [rate('outcome.correct_answers', good, len(checks)), *observations], failures)


def model_missing():
    """Absent parts of the local embedding model. The check loads no model."""
    from importlib.util import find_spec

    absent = [name for name in ('numpy', 'tokenizers', 'safetensors', 'torch', 'transformers') if find_spec(name) is None]
    if absent:
        return [f'the Python package {name} is absent' for name in absent]
    paths()
    import embedding

    return [f'the file {name} of the local model {MODEL} is absent' for name in embedding.missing_files(MODEL)]


# ---------------------------------------------------------------- new databases

def build_statements(path, rows):
    """New database with the schema of the product. rows: dict(id, text, scope='', limits='', aliases=[(label, language)])."""
    paths()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(open_database(path)) as db:
        db.execute('PRAGMA synchronous=OFF')
        for name in ('schema.sql', 'ontology.sql'):
            db.executescript((ROOT / 'kb' / name).read_text(encoding='utf-8'))
        with db:
            db.execute("INSERT INTO source_document VALUES('DOC-B','Benchmark records','Invented records',NULL,NULL)")
            db.execute("INSERT INTO document_edition VALUES('ED-B','DOC-B','1','benchmark','https://example.invalid/b',NULL,NULL)")
            db.execute("INSERT INTO document_section VALUES('SEC-B','ED-B','records',NULL,NULL)")
            add_statements(db, rows)
    return path


def add_statements(db, rows):
    aliases = []

    def values():
        for row in rows:
            aliases.extend((label, language, row['id']) for label, language in row.get('aliases', ()))
            yield (row['id'], 'SEC-B', 'requirement', row['text'], row.get('scope', ''), row.get('limits', ''), 'reviewed',
                   'synthetic', None)
    db.executemany('INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,'
                   'status,acquisition,procedure_choice) VALUES(?,?,?,?,?,?,?,?,?)', values())
    db.executemany("INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES(?,?,?,'SEC-B')", aliases)


def build_facts(folder, facts, rules=(), reason=True):
    """New knowledge base in folder with invented facts and rules. Return (path, summary of the reasoner or None).

    facts: rows subject, predicate, object and optionally a dict with datatype, annotations, valid_from and valid_until.
    A row with a datatype is a literal. rules: records with rule_id, body, head and optionally negated, filters,
    exceptions, version, status, valid_from and valid_until.
    """
    paths()
    import build
    from test_reasoner import PASSAGE, load, new_kb

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = new_kb(folder)
    rows = []
    for subject, predicate, value, *more in facts:
        extra = more[0] if more else {}
        rows.append(dict(triple=[subject, predicate, value], object_kind='literal' if extra.get('datatype') else 'entity',
                         passage_id=PASSAGE, **extra))
    load(path, dict(facts=rows, rules=[dict(dict(kind='kb', stratum=0, priority=50, passage_id=PASSAGE, version=1,
                                                 condition='Invented condition.', action='Invented action.'), **rule)
                                       for rule in rules]))
    return path, build.run_step('reason', path, None, folder, None) if reason else None


def readonly(path):
    db = open_database(Path(path).resolve(), 'ro', wait=5, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    return db


# ---------------------------------------------------------------- readers that follow each page to the end

def product_search(db, args):
    """One call of the search that the clients of the product use."""
    paths()
    from kb_search_production import api_search

    return api_search(db, args)


def text_of(row):
    """Text that a client sees in one record of a search page."""
    record = row.get('record') or {}
    return str(record.get('statement_text') or record.get('summary') or '')


def read_pages(call, args, key='matches', most=100000):
    """Follow a paged call to its end. Return rows, page count, the stop and its reason.

    The stop is 'end' when the tool declares a complete result, 'open' when the tool names an incomplete state or an open
    remainder without a way to continue, and 'refused' when the tool refuses the continuation that it gave.
    """
    rows, offset, pages, snapshot, args = [], 0, 0, None, dict(args)
    while True:
        try:
            page = call({**args, **({'offset': offset} if offset else {}),
                         **({'snapshot': snapshot} if offset and snapshot else {})})
        except ValueError as error:
            if not pages:
                raise
            return dict(rows=rows, pages=pages, stop='refused', reason=str(error))
        pages += 1
        rows += page[key]
        state = page['page']
        after = state.get('next_offset')
        if state.get('has_more') and after is not None and after > offset and pages < most:
            offset, snapshot = after, state.get('snapshot')
            continue
        reasons = [str(row.get('reason') or row.get('index') or '') for row in page.get('sources', ())
                   if row.get('outcome') == 'incomplete']
        if state.get('has_more') or page.get('outcome') == 'incomplete':
            return dict(rows=rows, pages=pages, stop='open', reason=page.get('diagnostic') or '; '.join(reasons)
                        or '; '.join(page.get('reasons') or ()) or 'the tool names a remainder and gives no continuation')
        return dict(rows=rows, pages=pages, stop='end', reason='')


# ---------------------------------------------------------------- vectors

class Parts:
    """Holder of the model and of the matrices for one process, with the interface that vector_index.Searcher uses."""

    def __init__(self):
        import threading

        self.lock, self.values, self.threads, self.errors, self.seconds = threading.RLock(), {}, {}, {}, {}

    def get(self, name, load):
        if name not in self.values:
            self.values[name] = load()
        return self.values[name]


class Vectors:
    """Vectors of one database: build into a cache file, then search with every record compared."""

    def __init__(self, source, target):
        paths()
        import embedding
        import vector_index

        spec = embedding.registry()['models'][MODEL]
        self.size, self.full = spec['size'], spec['full_size']
        self.source, self.target, self.tool = Path(source), Path(target), vector_index
        self.searcher, self.parts = vector_index.Searcher(), Parts()

    def build(self):
        self.tool.build(self.source, MODEL, [self.size, self.full], target=self.target, device='cpu')

    def search(self, text, kinds=('statement',)):
        return self.searcher.search(self.parts, str(self.target), MODEL, self.size, text, kinds=list(kinds),
                                    full_size=self.full)['records']


def vectors_on(source, target):
    """Turn the vector option on in the settings folder of this attempt and wait for the model process of this attempt."""
    import atexit
    import shutil
    import time

    from harness import local_models

    place = local_models.vector_index_path(source)
    place.parent.mkdir(parents=True, exist_ok=True)
    if not place.exists():
        shutil.copyfile(target, place)     # a cache file of this run, no knowledge base
    local_models.change(vectors=True, model=MODEL)
    record = local_models.vector_model(local_models.settings(), source)
    atexit.register(local_models.stop)
    end = time.monotonic() + 90
    while time.monotonic() < end:
        if local_models.request('search', 5, wait=True, index=record['index'], model=record, size=record['size'],
                                full_size=record['full_size'], text='start', kinds=['statement'], limit=1) is not None:
            return
    raise TimeoutError('the local model process gave no answer in 90 s')


def vectors_off():
    from harness import local_models

    local_models.stop()


# ---------------------------------------------------------------- ranked retrieval, definitions of the source trec-eval

def ordered(run):
    """Records in the order of the scorer: highest score first, and equal scores in reverse order of the identifier."""
    return [ident for ident, _ in sorted(sorted(run, key=lambda row: row[0], reverse=True), key=lambda row: -row[1])]


def ranking(order, qrels, cuts=(1, 5, 10)):
    """Measures of one query. order: identifiers, best first. qrels: {identifier: level}. None without a relevant record."""
    from math import log2

    wanted = {ident: level for ident, level in qrels.items() if level >= 1}
    if not wanted:
        return None
    ranks = [rank for rank, ident in enumerate(order, 1) if ident in wanted]

    def gain(levels):
        return sum(level / log2(rank + 1) for rank, level in enumerate(levels, 1))
    found, best = [wanted.get(ident, 0) for ident in order], sorted(wanted.values(), reverse=True)
    return dict({f'recall_at_{k}': sum(rank <= k for rank in ranks) / len(wanted) for k in cuts},
                **{f'P_at_{k}': sum(rank <= k for rank in ranks) / k for k in cuts},
                **{f'ndcg_cut_{k}': gain(found[:k]) / gain(best[:k]) for k in cuts},
                recip_rank=1 / ranks[0] if ranks else 0.0,
                AP=sum(count / rank for count, rank in enumerate(ranks, 1)) / len(wanted),
                ndcg=gain(found) / gain(best))


def percentile(values, share):
    """Linear interpolation at the position (n - 1) * share / 100 of the sorted values; None without a value."""
    rows = sorted(values)
    if not rows:
        return None
    place = (len(rows) - 1) * share / 100
    low = int(place)
    high = min(low + 1, len(rows) - 1)
    return rows[low] + (rows[high] - rows[low]) * (place - low)

#!/usr/bin/env python3
"""Bounded, offline measurements for the current SQLite search path and a synthetic FTS5 index.

Scores (score_version 2): precision_at_r is the share of judged records in the first R results. R is the count of judged
records, so a perfect result gives 1. A case without a judged record gives null there, and its
false_positive_count_at_10 holds its result. precision_at_10 divides the hits by 10, and precision_at_10_max is its
highest possible value for the case.
Times: a run that reached the time limit enters the median and the percentiles with the limit as its value.
censored_count is the count of these runs. The key NAME_lower_bound is true when such a run determines the value NAME:
the real time is then at least the shown value.
Rows: requested_rows is the count that the command names, rows is the count that the fixture holds. When they differ,
the benchmark measures the present fixture, marks the result with row_count_match false, prints both counts and ends
with exit code 4.
"""
from __future__ import annotations

import argparse
import difflib
import json
import random
import re
from pathlib import Path
import resource
import sqlite3
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / 'tmp/kb-exploration-search'

# These six records define the judged set. Filler rows never contain these uncommon tokens.
JUDGED = [
    {'id': 'R-ID-AX17', 'title': 'AX17 hydraulic pump', 'body': 'Pump design reference for the test fixture.'},
    {'id': 'R-PHRASE-01', 'title': 'thermal boundary condition', 'body': 'Thermal boundary condition defines the model surface.'},
    {'id': 'R-TYPO-01', 'title': 'thermal analysis', 'body': 'Thermal analysis for pressure vessel design.'},
    {'id': 'R-ALIAS-01', 'title': 'rotary actuator', 'body': 'Actuator selection and sizing notes.'},
    {'id': 'R-MULTI-01', 'title': 'finite element mesh', 'body': 'Finite element mesh refinement procedure.'},
    {'id': 'R-NEGATIVE-01', 'title': 'unrelated example', 'body': 'A record without the requested vocabulary.'},
]
CASES = [
    {'name': 'id', 'kind': 'id', 'query': 'R-ID-AX17', 'relevant': ['R-ID-AX17']},
    {'name': 'phrase', 'kind': 'phrase', 'query': '"thermal boundary"', 'relevant': ['R-PHRASE-01']},
    {'name': 'typo', 'kind': 'typo', 'query': 'theraml', 'relevant': ['R-TYPO-01']},
    {'name': 'alias', 'kind': 'alias', 'query': 'hydraulic unit', 'relevant': ['R-ALIAS-01']},
    {'name': 'multiword', 'kind': 'multiword', 'query': 'finite refinement', 'relevant': ['R-MULTI-01']},
    {'name': 'negative', 'kind': 'negative', 'query': 'zzqvnonexistenttoken', 'relevant': []},
]
SCORE_VERSION = 2
VOCABULARY_LIMIT = 200_000   # words that a typo query reads; 0 reads all words
ROW_COUNT_DIFFERS = 4        # exit code
ALIASES = [('hydraulic unit', 'R-ALIAS-01')]


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * p + .5)))
    return ordered[index]


def time_statistic(samples, p=None, rank=percentile):
    """The percentile p (without p: the median) of the samples (milliseconds, censored), and True when a censored sample
    determines the value. The real time of a censored sample is at least its milliseconds."""
    if not samples:
        return None, False
    values = sorted(value for value, _ in samples)
    value = statistics.median(values) if p is None else rank(values, p)
    top = values[len(values) // 2] if p is None else value
    return value, any(censored and sample <= top for sample, censored in samples)


def time_statistics(names, samples, rank=percentile):
    """The keys NAME and NAME_lower_bound for each NAME of names, a map from a name to p."""
    result = {}
    for name, p in names.items():
        result[name], result[name + '_lower_bound'] = time_statistic(samples, p, rank)
    return result


def reached_limit(error, started, timeout_s):
    return 'interrupt' in str(error).lower() or time.perf_counter() - started >= timeout_s


def row_counts(requested, rows):
    return {'requested_rows': requested, 'rows': rows, 'row_count_match': requested == rows}


def row_count_note(path, corpus):
    return (f"The fixture {path} holds {corpus['rows']} rows, and the request names {corpus['requested_rows']} rows. "
            f"Each time and count of this result belongs to {corpus['rows']} rows.")


def draw(db, columns, source, order, count, seed):
    """Draw count rows of source with a fixed seed over the complete table. Return the count of rows and the rows."""
    total = db.execute(f'SELECT count(*) FROM {source}').fetchone()[0]
    picks = random.Random(seed).sample(range(total), min(count, total))
    return total, [db.execute(f'SELECT {columns} FROM {source} ORDER BY {order} LIMIT 1 OFFSET ?', (pick,)).fetchone()
                   for pick in picks]


def sqlite_index_bytes(db, prefix):
    try:
        row = db.execute('SELECT sum(pgsize) FROM dbstat WHERE name LIKE ?', (prefix + '%',)).fetchone()
        return row[0]
    except sqlite3.Error:
        return None

def rss_bytes():
    # Linux reports KiB; macOS reports bytes. This runner targets Linux in CI and local use.
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak * 1024 if sys.platform != 'darwin' else peak)


def create_synthetic(path: Path, rows: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.execute('PRAGMA journal_mode=OFF')
    db.execute('PRAGMA synchronous=OFF')
    db.execute('CREATE TABLE records(id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL)')
    db.execute('CREATE VIRTUAL TABLE search_fts USING fts5(id UNINDEXED,title,body)')
    db.execute('CREATE TABLE aliases(alias TEXT NOT NULL, id TEXT NOT NULL)')
    started = time.perf_counter()
    batch = []
    for i in range(rows):
        if i < len(JUDGED):
            record = JUDGED[i]
        else:
            record = {'id': f'R-{i:08d}', 'title': f'engineering record {i % 997}',
                      'body': f'procedure material boundary method revision {i % 113}'}
        batch.append((record['id'], record['title'], record['body']))
        if len(batch) == 10_000 or i + 1 == rows:
            with db:
                db.executemany('INSERT INTO records VALUES(?,?,?)', batch)
                db.executemany('INSERT INTO search_fts VALUES(?,?,?)', batch)
            batch.clear()
    with db:
        db.executemany('INSERT INTO aliases VALUES(?,?)', ALIASES)
        db.execute('CREATE VIRTUAL TABLE search_vocab USING fts5vocab(search_fts,\'row\')')
    elapsed = time.perf_counter() - started
    db.close()
    return elapsed


def vocabulary_read(db, limit=VOCABULARY_LIMIT):
    """The count of words that a typo query reads and the count of all words."""
    total = db.execute('SELECT count(*) FROM search_vocab').fetchone()[0]
    return {'limit': limit, 'read': min(limit, total) if limit else total, 'total': total}


def typo_candidates(db, term, limit=VOCABULARY_LIMIT):
    words = [row[0] for row in db.execute('SELECT term FROM search_vocab ORDER BY term LIMIT ?', (limit or -1,))]
    return difflib.get_close_matches(term, words, n=3, cutoff=.70)


def synthetic_sql(db, case, vocabulary_limit=VOCABULARY_LIMIT):
    kind, term = case['kind'], case['query']
    if kind == 'id':
        return 'SELECT id FROM records WHERE id=? LIMIT 10', (term,)
    if kind == 'alias':
        return 'SELECT id FROM aliases WHERE alias=? COLLATE NOCASE LIMIT 10', (term,)
    if kind == 'negative':
        return 'SELECT id FROM search_fts WHERE search_fts MATCH ? ORDER BY rank LIMIT 10', (term,)
    if kind == 'phrase':
        return 'SELECT id FROM search_fts WHERE search_fts MATCH ? ORDER BY rank LIMIT 10', (term,)
    if kind == 'typo':
        alternatives = typo_candidates(db, term, vocabulary_limit)
        if not alternatives:
            return 'SELECT id FROM search_fts WHERE search_fts MATCH ? LIMIT 10', ('zzqvnonexistenttoken',)
        query = ' OR '.join('"' + word.replace('"', '""') + '"' for word in alternatives)
    else:
        query = ' AND '.join('"' + word.replace('"', '""') + '"' for word in term.split())
    return 'SELECT id FROM search_fts WHERE search_fts MATCH ? ORDER BY rank LIMIT 10', (query,)


def scan_sql(db, case, vocabulary_limit=VOCABULARY_LIMIT):
    kind, term = case['kind'], case['query']
    if kind == 'id':
        return 'SELECT id FROM records WHERE id=? LIMIT 10', (term,)
    if kind == 'alias':
        return 'SELECT id FROM aliases WHERE alias=? COLLATE NOCASE LIMIT 10', (term,)
    if kind == 'typo':
        alternatives = typo_candidates(db, term, vocabulary_limit)
        if not alternatives:
            return 'SELECT id FROM records WHERE 0', ()
        return ('SELECT id FROM records WHERE ' + ' OR '.join('instr(lower(title||\' \'||body),?)>0'
                for _ in alternatives) + ' LIMIT 10', tuple(x.lower() for x in alternatives))
    if kind == 'phrase':
        phrase = term.strip('"').lower()
        return "SELECT id FROM records WHERE instr(lower(title||' '||body),?)>0 LIMIT 10", (phrase,)
    if kind == 'negative':
        return "SELECT id FROM records WHERE instr(lower(title||' '||body),?)>0 LIMIT 10", (term.lower(),)
    terms = [word.lower() for word in term.split()]
    return ('SELECT id FROM records WHERE ' + ' AND '.join("instr(lower(title||' '||body),?)>0" for _ in terms)
            + ' LIMIT 10', tuple(terms))


def timed_query(db, sql, params, timeout_s, deadline=None):
    deadline = deadline if deadline is not None else time.monotonic() + timeout_s
    db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5_000)
    start = time.perf_counter()
    cursor = db.execute(sql, params)
    first = cursor.fetchone()
    first_ms = (time.perf_counter() - start) * 1000
    rows = [first[0]] if first else []
    rows.extend(row[0] for row in cursor)
    total_ms = (time.perf_counter() - start) * 1000
    db.set_progress_handler(None, 0)
    return rows, first_ms, total_ms


def score(rows, relevant):
    top = rows[:10]
    expected = set(relevant)
    found = set(top) & expected
    return {'precision_at_r': len(expected.intersection(rows[:len(expected)])) / len(expected) if expected else None,
            'precision_at_10': len(found) / 10, 'precision_at_10_max': min(len(expected), 10) / 10,
            'false_positive_count_at_10': len([row for row in top if row not in expected]),
            'recall': len(found) / len(expected) if expected else None,
            'hits_at_10': len(found), 'relevant_count': len(expected)}


def run_synthetic(path, rows, repeats, timeout_s, mode, rebuild=False, vocabulary_limit=VOCABULARY_LIMIT):
    if rebuild or not path.exists():
        build_s = create_synthetic(path, rows)
    else:
        build_s = None
    db = sqlite3.connect(path)
    db.execute('PRAGMA query_only=ON')
    output = {'corpus': str(path), **row_counts(rows, db.execute('SELECT count(*) FROM records').fetchone()[0]),
              'vocabulary': vocabulary_read(db, vocabulary_limit),
              'build_seconds': build_s, 'database_bytes': path.stat().st_size,
              'index_bytes': sqlite_index_bytes(db, 'search_fts'), 'repeats': repeats,
              'timeout_seconds_per_query': timeout_s, 'modes': {}}
    for engine in ([mode] if mode != 'both' else ['scan', 'fts5']):
        measured = []
        first_values, total_values = [], []
        for case in CASES:
            samples, rows_seen, errors = [], [], []
            for _ in range(repeats):
                started = time.perf_counter()
                deadline = started + timeout_s
                db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5_000)
                try:
                    sql, params = (scan_sql if engine == 'scan' else synthetic_sql)(db, case, vocabulary_limit)
                    query_prep_ms = (time.perf_counter() - started) * 1000
                    hits, first_ms, total_ms = timed_query(db, sql, params, timeout_s, deadline=deadline)
                    samples.append((first_ms + query_prep_ms, total_ms + query_prep_ms, False))
                    rows_seen = hits
                except sqlite3.OperationalError as exc:
                    errors.append(str(exc))
                    db.set_progress_handler(None, 0)
                    if reached_limit(exc, started, timeout_s):
                        samples.append((timeout_s * 1000, timeout_s * 1000, True))
            first, total = ([(row[i], row[2]) for row in samples] for i in (0, 1))
            if samples:
                first_values.append(time_statistic(first))
                total_values.append(time_statistic(total))
            measured.append({'name': case['name'], 'kind': case['kind'], 'query': case['query'],
                             'results': rows_seen, 'judged': score(rows_seen, case['relevant']),
                             **time_statistics({'first_result_ms': None}, first),
                             **time_statistics({'total_ms': None}, total),
                             'censored_count': sum(row[2] for row in samples),
                             'timed_out_or_failed': errors})
        output['modes'][engine] = {'queries': measured,
                                   'censored_count': sum(row['censored_count'] for row in measured),
                                   **time_statistics({'first_result_p50_ms': .50, 'first_result_p95_ms': .95}, first_values),
                                   **time_statistics({'total_p50_ms': .50, 'total_p95_ms': .95}, total_values)}
    output['peak_rss_bytes'] = rss_bytes()
    output['peak_rss_scope'] = 'process high-water mark, including fixture build and both search modes'
    db.close()
    return output


def existing_cases(db, seed):
    """One drawn statement for each kind of case, so that the cases cover the complete table."""
    total, rows = draw(db, 'statement_id,statement_text', 'source_statement', 'statement_id', 4, seed)
    if not rows:
        return [], {'seed': seed, 'statements': 0}
    rows = [rows[i % len(rows)] for i in range(4)]

    def phrase(text, sid):
        words = [m.group(0) for m in re.finditer(r'[A-Za-z0-9]{4,}', text)]
        if len(words) < 2:
            return words[0] if words else sid
        start = text.find(words[0])
        return text[start:text.find(words[1], start + len(words[0])) + len(words[1])]

    def typo(text):
        word = next((m.group(0) for m in re.finditer(r'[A-Za-z0-9]{5,}', text)), None)
        return word[0] + ('x' if word[1].lower() != 'x' else 'z') + word[2:] if word else 'zzqvnonexistenttoken'

    cases = [
        {'name': 'id', 'query': rows[0][0], 'relevant': [rows[0][0]]},
        {'name': 'phrase', 'query': phrase(rows[1][1], rows[1][0]), 'relevant': [rows[1][0]]},
        {'name': 'multiword', 'query': phrase(rows[2][1], rows[2][0]), 'relevant': [rows[2][0]]},
        {'name': 'typo', 'query': typo(rows[3][1]), 'relevant': [rows[3][0]]},
        {'name': 'negative', 'query': 'zzqvnonexistenttoken', 'relevant': []},
    ]
    if 'term_alias' in {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}:
        for label, sid in draw(db, 'label,statement_id', 'term_alias', 'label,statement_id', 1, seed)[1]:
            cases.append({'name': 'alias', 'query': label, 'relevant': [sid]})
    return cases, {'seed': seed, 'statements': total}


def run_existing(path, repeats, timeout_s, seed=1):
    """Measure read-only statements() searches from the package API, without copying KB rows."""
    sys.path.insert(0, str(ROOT / 'kb'))
    from mcp_catalog import records
    uri = path.resolve().as_uri() + '?mode=ro'
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    cases, case_draw = existing_cases(db, seed)
    if not cases:
        db.close()
        return {'database': str(path), 'status': 'no source statements'}
    summary = {'database': str(path), 'read_only': True, 'database_bytes': path.stat().st_size,
               'index_bytes': sqlite_index_bytes(db, 'statement_fts'), 'build_seconds': None, 'row_counts': {},
               'search_api': 'mcp_catalog.records(statements)', 'case_draw': case_draw, 'queries': []}
    for table in ('source_statement', 'src_source_passage', 'kb_fact'):
        if db.execute('SELECT 1 FROM sqlite_schema WHERE type=? AND name=?', ('table', table)).fetchone():
            summary['row_counts'][table] = db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
    for case in cases:
        times, first_times, hits = [], [], []
        failures = []
        for _ in range(repeats):
            started = time.perf_counter()
            try:
                # records() materializes the API page; its first-result latency equals its return latency.
                deadline = time.monotonic() + timeout_s
                db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5_000)
                first_rows = records(db, 'statements', {'term': case['query'], 'limit': 1})
                first_elapsed = (time.perf_counter() - started) * 1000
                rows = records(db, 'statements', {'term': case['query'], 'limit': 10})
                elapsed = (time.perf_counter() - started) * 1000
                db.set_progress_handler(None, 0)
                first_times.append((first_elapsed, False))
                times.append((elapsed, False))
                hits = [r['statement_id'] for r in rows]
            except Exception as exc:
                db.set_progress_handler(None, 0)
                failures.append(type(exc).__name__ + ': ' + str(exc))
                if reached_limit(exc, started, timeout_s):
                    first_times.append((timeout_s * 1000, True))
                    times.append((timeout_s * 1000, True))
        summary['queries'].append({'name': case['name'], 'query': case['query'], 'results': hits,
                                   'judged': score(hits, case['relevant']),
                                   **time_statistics({'first_result_ms_median': None, 'first_result_p50_ms': .50,
                                                      'first_result_p95_ms': .95}, first_times),
                                   **time_statistics({'total_ms_median': None, 'total_p50_ms': .50,
                                                      'total_p95_ms': .95}, times),
                                   'censored_count': sum(censored for _, censored in times),
                                   'timed_out_or_failed': failures})
    db.close()
    summary['peak_rss_bytes'] = rss_bytes()
    summary['peak_rss_scope'] = 'process high-water mark, including the preceding synthetic run and earlier KBs'
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--synthetic-rows', type=int, default=1_000_000)
    parser.add_argument('--synthetic-db', type=Path, default=DEFAULT_OUT / 'synthetic-1m.sqlite3')
    parser.add_argument('--existing', type=Path, action='append', default=[])
    parser.add_argument('--out', type=Path, default=DEFAULT_OUT / 'result.json')
    parser.add_argument('--repeats', type=int, default=7)
    parser.add_argument('--timeout-seconds', type=float, default=5.0)
    parser.add_argument('--mode', choices=('both', 'scan', 'fts5'), default='both')
    parser.add_argument('--rebuild-synthetic', action='store_true',
                        help='replace the synthetic database and measure a fresh index build')
    parser.add_argument('--vocabulary-limit', type=int, default=VOCABULARY_LIMIT,
                        help='words of the vocabulary that a typo query reads (default %(default)s, 0 for all words)')
    parser.add_argument('--seed', type=int, default=1, help='seed of the drawn cases of an existing database')
    args = parser.parse_args(argv)
    if args.vocabulary_limit < 0:
        parser.error('vocabulary-limit must be 0 or more')
    if not 1 <= args.repeats <= 100 or not 1 <= args.synthetic_rows <= 10_000_000:
        parser.error('repeats must be 1..100 and synthetic rows must be 1..10,000,000')
    if not 0 < args.timeout_seconds <= 60:
        parser.error('timeout-seconds must be >0 and <=60')
    result = {'schema_version': 1, 'score_version': SCORE_VERSION, 'synthetic': run_synthetic(args.synthetic_db, args.synthetic_rows,
              args.repeats, args.timeout_seconds, args.mode, args.rebuild_synthetic, args.vocabulary_limit),
              'existing': [run_existing(p, args.repeats, args.timeout_seconds, args.seed)
              for p in args.existing]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2, ensure_ascii=False))
    corpus, words = result['synthetic'], result['synthetic']['vocabulary']
    if words['read'] < words['total']:
        print(f"Each typo query read {words['read']} of {words['total']} words of the vocabulary in alphabetical order. "
              '--vocabulary-limit 0 reads all words.', file=sys.stderr)
    if not corpus['row_count_match']:
        print(row_count_note(args.synthetic_db, corpus) + ' --rebuild-synthetic builds a fixture with the requested count.',
              file=sys.stderr)
        return ROW_COUNT_DIFFERS
    return 0


if __name__ == '__main__':
    sys.exit(main())

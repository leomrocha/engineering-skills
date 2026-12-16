#!/usr/bin/env python3
"""Bounded, offline measurements for the current SQLite search path and a synthetic FTS5 index."""
from __future__ import annotations

import argparse
import difflib
import json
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
ALIASES = [('hydraulic unit', 'R-ALIAS-01')]


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * p + .5)))
    return ordered[index]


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


def typo_candidates(db, term, cap=20_000):
    # Bound vocabulary reads so a large vocabulary cannot turn correction into a corpus scan.
    words = [row[0] for row in db.execute('SELECT term FROM search_vocab ORDER BY term LIMIT ?', (cap,))]
    return difflib.get_close_matches(term, words, n=3, cutoff=.70)


def synthetic_sql(db, case):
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
        alternatives = typo_candidates(db, term)
        if not alternatives:
            return 'SELECT id FROM search_fts WHERE search_fts MATCH ? LIMIT 10', ('zzqvnonexistenttoken',)
        query = ' OR '.join('"' + word.replace('"', '""') + '"' for word in alternatives)
    else:
        query = ' AND '.join('"' + word.replace('"', '""') + '"' for word in term.split())
    return 'SELECT id FROM search_fts WHERE search_fts MATCH ? ORDER BY rank LIMIT 10', (query,)


def scan_sql(db, case):
    kind, term = case['kind'], case['query']
    if kind == 'id':
        return 'SELECT id FROM records WHERE id=? LIMIT 10', (term,)
    if kind == 'alias':
        return 'SELECT id FROM aliases WHERE alias=? COLLATE NOCASE LIMIT 10', (term,)
    if kind == 'typo':
        alternatives = typo_candidates(db, term)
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
    return {'precision_at_10': len(found) / 10, 'recall': len(found) / len(expected) if expected else None,
            'hits_at_10': len(found), 'relevant_count': len(expected)}


def run_synthetic(path, rows, repeats, timeout_s, mode, rebuild=False):
    if rebuild or not path.exists():
        build_s = create_synthetic(path, rows)
    else:
        build_s = None
    db = sqlite3.connect(path)
    db.execute('PRAGMA query_only=ON')
    output = {'corpus': str(path), 'rows': db.execute('SELECT count(*) FROM records').fetchone()[0],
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
                    sql, params = (scan_sql if engine == 'scan' else synthetic_sql)(db, case)
                    query_prep_ms = (time.perf_counter() - started) * 1000
                    hits, first_ms, total_ms = timed_query(db, sql, params, timeout_s, deadline=deadline)
                    samples.append((first_ms + query_prep_ms, total_ms + query_prep_ms))
                    rows_seen = hits
                except sqlite3.OperationalError as exc:
                    errors.append(str(exc))
                    db.set_progress_handler(None, 0)
            if samples:
                first_values.append(statistics.median(x[0] for x in samples))
                total_values.append(statistics.median(x[1] for x in samples))
            measured.append({'name': case['name'], 'kind': case['kind'], 'query': case['query'],
                             'results': rows_seen, 'judged': score(rows_seen, case['relevant']),
                             'first_result_ms': statistics.median(x[0] for x in samples) if samples else None,
                             'total_ms': statistics.median(x[1] for x in samples) if samples else None,
                             'timed_out_or_failed': errors})
        output['modes'][engine] = {'queries': measured,
                                   'first_result_p50_ms': percentile(first_values, .50),
                                   'first_result_p95_ms': percentile(first_values, .95),
                                   'total_p50_ms': percentile(total_values, .50),
                                   'total_p95_ms': percentile(total_values, .95)}
    output['peak_rss_bytes'] = rss_bytes()
    output['peak_rss_scope'] = 'process high-water mark, including fixture build and both search modes'
    db.close()
    return output


def run_existing(path, repeats, timeout_s):
    """Measure read-only statements() searches from the package API, without copying KB rows."""
    sys.path.insert(0, str(ROOT / 'kb'))
    from mcp_catalog import records
    uri = path.resolve().as_uri() + '?mode=ro'
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    source = db.execute('SELECT statement_id,statement_text FROM source_statement ORDER BY statement_id LIMIT 1').fetchone()
    if source is None:
        db.close()
        return {'database': str(path), 'status': 'no source statements'}
    sid, text = source[0], source[1]
    words = [m.group(0) for m in re.finditer(r'[A-Za-z0-9]{4,}', text)]
    phrase = text[text.find(words[0]):text.find(words[1]) + len(words[1])] if len(words) >= 2 else (words[0] if words else sid)
    typo = (words[0][0] + ('x' if words[0][1].lower() != 'x' else 'z') + words[0][2:]
            if words and len(words[0]) > 4 else 'zzqvnonexistenttoken')
    cases = [
        {'name': 'id', 'query': sid, 'relevant': [sid]},
        {'name': 'phrase', 'query': phrase, 'relevant': [sid]},
        {'name': 'multiword', 'query': phrase, 'relevant': [sid]},
        {'name': 'typo', 'query': typo, 'relevant': [sid]},
        {'name': 'negative', 'query': 'zzqvnonexistenttoken', 'relevant': []},
    ]
    if 'term_alias' in {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}:
        alias = db.execute('SELECT label,statement_id FROM term_alias ORDER BY label LIMIT 1').fetchone()
        if alias:
            cases.append({'name': 'alias', 'query': alias[0], 'relevant': [alias[1]]})
    summary = {'database': str(path), 'read_only': True, 'database_bytes': path.stat().st_size,
               'index_bytes': sqlite_index_bytes(db, 'statement_fts'), 'build_seconds': None, 'row_counts': {},
               'search_api': 'mcp_catalog.records(statements)', 'queries': []}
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
                first_times.append(first_elapsed); times.append(elapsed)
                hits = [r['statement_id'] for r in rows]
            except Exception as exc:
                db.set_progress_handler(None, 0)
                failures.append(type(exc).__name__ + ': ' + str(exc))
        summary['queries'].append({'name': case['name'], 'query': case['query'], 'results': hits,
                                   'judged': score(hits, case['relevant']),
                                   'first_result_ms_median': statistics.median(first_times) if first_times else None,
                                   'total_ms_median': statistics.median(times) if times else None,
                                   'first_result_p50_ms': percentile(first_times, .50),
                                   'first_result_p95_ms': percentile(first_times, .95),
                                   'total_p50_ms': percentile(times, .50),
                                   'total_p95_ms': percentile(times, .95),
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
    args = parser.parse_args(argv)
    if not 1 <= args.repeats <= 100 or not 1 <= args.synthetic_rows <= 10_000_000:
        parser.error('repeats must be 1..100 and synthetic rows must be 1..10,000,000')
    if not 0 < args.timeout_seconds <= 60:
        parser.error('timeout-seconds must be >0 and <=60')
    result = {'schema_version': 1, 'synthetic': run_synthetic(args.synthetic_db, args.synthetic_rows,
              args.repeats, args.timeout_seconds, args.mode, args.rebuild_synthetic),
              'existing': [run_existing(p, args.repeats, args.timeout_seconds)
              for p in args.existing]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()

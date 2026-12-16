#!/usr/bin/env python3
"""Measure the production page search API against a generated KB and read-only packaged KBs.

The synthetic database uses the repository statement/ontology schema. Search goes through
catalog_search.search_kbs(page_size=...), production FTS5 index construction, production
bounded fallback, and production record hydration. The script creates no source-data copy.
All generated databases and index sidecars belong under tmp/kb-exploration-search/.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import resource
import sqlite3
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / 'kb'
sys.path.insert(0, str(KB))
DEFAULT_ROOT = ROOT / 'tmp/kb-exploration-search/production'
DEFAULT_REAL_KB = ROOT / 'kb/controlled-language/ontology.sqlite3'

SPECIAL = [
    ('S-BENCH-ID-AX17', 'Pump and drive reference', 'Hydraulic pump AX17 delivers rated pressure for the test fixture.'),
    ('S-BENCH-PHRASE-01', 'Thermal boundary condition', 'Thermal boundary condition defines the model surface and heat transfer.'),
    ('S-BENCH-PHRASE-02', 'Thermal boundary report', 'Thermal boundary condition controls the enclosure test.'),
    ('S-BENCH-TYPO-01', 'Thermal analysis', 'Thermal analysis evaluates the pressure vessel under cyclic load.'),
    ('S-BENCH-ALIAS-01', 'Rotary actuator sizing', 'Rotary actuator selection and sizing notes for a valve.'),
    ('S-BENCH-MULTI-01', 'Bearing wear limit', 'Bearing wear limit defines the inspection replacement criterion.'),
    ('S-BENCH-MULTI-02', 'Bearing wear inspection', 'Inspect bearing wear against the published limit.'),
    ('S-BENCH-SUBSTRING-01', 'Microhoneycomb core', 'Microhoneycomb core panel supports the lightweight enclosure.'),
    ('S-BENCH-WILDCARD-01', 'Hydraulic pump sealX', 'Hydraulic pump sealX inspection identifies leakage at rated pressure.'),
    ('S-BENCH-UPDATE-01', 'Legacy valve calibration', 'Legacy valve calibration record before freshness update.'),
]
SYNTHETIC_CASES = [
    {'name': 'identifier', 'mode': 'exact', 'term': 'S-BENCH-ID-AX17', 'relevant': ['S-BENCH-ID-AX17']},
    {'name': 'phrase', 'mode': 'phrase', 'term': 'thermal boundary condition',
     'relevant': ['S-BENCH-PHRASE-01', 'S-BENCH-PHRASE-02']},
    {'name': 'typo', 'mode': 'typo', 'term': 'theraml', 'relevant': ['S-BENCH-TYPO-01']},
    {'name': 'alias', 'mode': 'exact', 'term': 'hydraulic actuator', 'relevant': ['S-BENCH-ALIAS-01']},
    {'name': 'multiword', 'mode': 'auto', 'term': 'bearing wear limit',
     'relevant': ['S-BENCH-MULTI-01', 'S-BENCH-MULTI-02']},
    {'name': 'substring', 'mode': 'substring', 'term': 'honeycomb', 'relevant': ['S-BENCH-SUBSTRING-01']},
    {'name': 'wildcard', 'mode': 'wildcard', 'term': 'hydraulic* seal?', 'relevant': ['S-BENCH-WILDCARD-01']},
    {'name': 'negative', 'mode': 'auto', 'term': 'zzqvnonexistenttoken', 'relevant': []},
]


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(p * len(ordered)) - 1))]


def peak_rss_bytes():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == 'darwin' else peak * 1024)


def source_token(db):
    from search_index import _source_token
    return _source_token(db)


def readonly(path):
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    return db


def create_synthetic(path: Path, rows: int):
    """Create a deterministic production-schema fixture; return build duration and row count."""
    if rows < len(SPECIAL) or rows > 1_000_000:
        raise ValueError('synthetic rows must be from 10 to 1,000,000')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    started = time.perf_counter()
    try:
        db.execute('PRAGMA journal_mode=OFF')
        db.execute('PRAGMA synchronous=OFF')
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript((KB / 'schema.sql').read_text(encoding='utf-8'))
        db.executescript((KB / 'ontology.sql').read_text(encoding='utf-8'))
        db.execute("INSERT INTO source_document VALUES('DOC-BENCH','Benchmark fixture','Synthetic engineering records',NULL,NULL)")
        db.execute("INSERT INTO document_edition VALUES('ED-BENCH','DOC-BENCH','1','benchmark','https://example.invalid/fixture',NULL,NULL)")
        db.execute("INSERT INTO document_section VALUES('SEC-BENCH','ED-BENCH','fixture records',NULL,NULL)")
        db.commit()

        def statement_rows():
            for ident, title, text in SPECIAL:
                yield (ident, 'SEC-BENCH', 'requirement', text, 'engineering test fixture',
                       'fixture limit', 'reviewed', 'synthetic', None)
            components = ('pump', 'valve', 'actuator', 'bearing', 'gearbox', 'beam', 'enclosure', 'rotor')
            actions = ('inspection', 'sizing', 'pressure test', 'load check', 'alignment', 'replacement')
            conditions = ('rated pressure', 'cyclic load', 'thermal boundary', 'corrosion exposure', 'service interval')
            metrics = ('leakage', 'wear', 'temperature', 'deflection', 'clearance', 'vibration')
            for i in range(rows - len(SPECIAL)):
                component = components[i % len(components)]
                action = actions[(i // 3) % len(actions)]
                condition = conditions[(i // 7) % len(conditions)]
                metric = metrics[(i // 11) % len(metrics)]
                common = ' Hydraulic pump maintenance procedure.' if i % 50 == 0 else ''
                text = (f'For the {component}, perform {action} under {condition}. '
                        f'Record {metric} and compare the result with the approved operating limit.{common}')
                yield (f'S-FILLER-{i:08d}', 'SEC-BENCH', 'requirement', text,
                       'equipment design and maintenance', 'fixture values only', 'reviewed', 'synthetic', None)

        db.execute('BEGIN')
        batch = []
        for row in statement_rows():
            batch.append(row)
            if len(batch) == 10_000:
                db.executemany('INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition,procedure_choice) VALUES(?,?,?,?,?,?,?,?,?)', batch)
                batch.clear()
        if batch:
            db.executemany('INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition,procedure_choice) VALUES(?,?,?,?,?,?,?,?,?)', batch)
        db.execute("INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES('hydraulic actuator','en','S-BENCH-ALIAS-01','SEC-BENCH')")
        db.commit()
        elapsed = time.perf_counter() - started
        return {'seconds': elapsed, 'rows': db.execute('SELECT count(*) FROM source_statement').fetchone()[0]}
    except BaseException:
        db.rollback()
        db.close()
        path.unlink(missing_ok=True)
        raise
    finally:
        if db:
            db.close()


def api_context(db, alias='benchmark'):
    from mcp_catalog import capabilities, records as hydrate

    layers, tools = capabilities(db)
    catalog = {alias: {'kb': alias, 'layers': layers, 'tools': tools}}
    databases = {alias: db}

    def dispatch(available, operation, args):
        target = args['kb']
        if operation in {'statement_source', 'passage_source'}:
            return {'result': hydrate(available[target], operation, args, alias=target)}
        raise ValueError('benchmark dispatch does not enable non-read search operations')

    def records(db_, operation, args, *, alias=None, exact_id=None):
        return hydrate(db_, operation, args, alias=alias, exact_id=exact_id)

    return databases, catalog, dispatch, records


def api_search(db, args, alias='benchmark'):
    from catalog_search import search_kbs

    databases, catalog, dispatch, records = api_context(db, alias)
    return search_kbs(databases, catalog, {'sources': [alias], **args}, dispatch, records)


def judged(result, relevant):
    ids = [row['id'] for row in result.get('matches', [])[:10]]
    expected = set(relevant)
    found = expected.intersection(ids)
    return {'precision_at_10': len(found) / 10,
            'recall': len(found) / len(expected) if expected else None,
            'hits_at_10': len(found), 'judged_relevant': len(expected),
            'false_positive_count_at_10': len([ident for ident in ids if ident not in expected]) if expected else len(ids)}


def query_samples(db, cases, repeats):
    rows = []
    all_first, all_total = [], []
    for case in cases:
        first_times, total_times, error_values = [], [], []
        final = None
        for _ in range(repeats):
            first_started = time.perf_counter()
            first = api_search(db, {'term': case['term'], 'mode': case['mode'], 'page_size': 1})
            first_ms = (time.perf_counter() - first_started) * 1000
            total_started = time.perf_counter()
            final = api_search(db, {'term': case['term'], 'mode': case['mode'], 'page_size': 10})
            total_ms = (time.perf_counter() - total_started) * 1000
            first_times.append(first_ms)
            total_times.append(total_ms)
            all_first.append(first_ms)
            all_total.append(total_ms)
            if first.get('outcome') == 'incomplete' or final.get('outcome') == 'incomplete':
                error_values.append('incomplete outcome')
        rows.append({'name': case['name'], 'mode': case['mode'], 'term': case['term'],
                     'expected_relevant_ids': case['relevant'],
                     'top_ids': [item['id'] for item in (final or {}).get('matches', [])[:10]],
                     'quality': judged(final or {}, case['relevant']),
                     'source_index': (final or {}).get('sources', [{}])[0].get('index'),
                     'source_outcome': (final or {}).get('sources', [{}])[0].get('outcome'),
                     'first_result_ms_p50': statistics.median(first_times) if first_times else None,
                     'first_result_ms_p95': percentile(first_times, .95),
                     'page10_total_ms_p50': statistics.median(total_times) if total_times else None,
                     'page10_total_ms_p95': percentile(total_times, .95),
                     'errors': error_values})
    summary = {'first_result_page_size': 1,
               'first_result_ms_p50': statistics.median(all_first) if all_first else None,
               'first_result_ms_p95': percentile(all_first, .95),
               'page10_total_ms_p50': statistics.median(all_total) if all_total else None,
               'page10_total_ms_p95': percentile(all_total, .95),
               'query_count': len(all_total), 'queries': rows}
    return summary


def fallback_baseline(db, cases, repeats=1):
    results = []
    for case in cases:
        samples, states = [], []
        final = None
        for _ in range(repeats):
            started = time.perf_counter()
            final = api_search(db, {'term': case['term'], 'mode': case['mode'], 'page_size': 10})
            samples.append((time.perf_counter() - started) * 1000)
            states.append((final.get('sources') or [{}])[0].get('index'))
        results.append({'name': case['name'], 'mode': case['mode'], 'term': case['term'],
                        'index': states[-1] if states else None,
                        'outcome': final.get('outcome') if final else None,
                        'ids': [item['id'] for item in (final or {}).get('matches', [])[:10]],
                        'quality': judged(final or {}, case['relevant']),
                        'latency_ms_p50': statistics.median(samples) if samples else None,
                        'latency_ms_p95': percentile(samples, .95)})
    return results


def page_check(db, term='pump'):
    first = api_search(db, {'term': term, 'mode': 'auto', 'page_size': 10, 'offset': 0})
    second = api_search(db, {'term': term, 'mode': 'auto', 'page_size': 10, 'offset': 10})
    first_ids = [item['id'] for item in first.get('matches', [])]
    second_ids = [item['id'] for item in second.get('matches', [])]
    return {'first_page_count': len(first_ids), 'second_page_count': len(second_ids),
            'first_next_offset': first.get('page', {}).get('next_offset'),
            'second_offset': second.get('page', {}).get('offset'),
            'has_more': first.get('page', {}).get('has_more'),
            'overlap_count': len(set(first_ids).intersection(second_ids)),
            'distinct_ids': len(set(first_ids + second_ids))}


def storage_bytes(path):
    try:
        with sqlite3.connect(path) as db:
            value = db.execute('SELECT sum(pgsize) FROM dbstat').fetchone()[0]
            return value
    except sqlite3.Error:
        return None


def build_and_run_synthetic(path, rows, repeats, fallback_repeats, rebuild):
    from search_index import _cache_path, build_index

    generation = create_synthetic(path, rows) if rebuild or not path.is_file() else {'seconds': None, 'rows': None}
    cache = Path(os.environ['XDG_CACHE_HOME'])
    index_path = _cache_path(path)
    index_path.unlink(missing_ok=True)
    with readonly(path) as db:
        count = db.execute('SELECT count(*) FROM source_statement').fetchone()[0]
        cases = SYNTHETIC_CASES
        fallback = fallback_baseline(db, cases, fallback_repeats)
        source_before = source_token(db)
        before_stat = path.stat()
        sidecar_started = time.perf_counter()
        build = build_index(path)
        index_build_seconds = time.perf_counter() - sidecar_started
        index_stat = index_path.stat()
        index_size = index_stat.st_size
        second_started = time.perf_counter()
        unchanged = build_index(path)
        unchanged_seconds = time.perf_counter() - second_started
        indexed = query_samples(db, cases, repeats)
        pagination = page_check(db)
        source_after_index = source_token(db)

    writer = sqlite3.connect(path)
    writer.execute("UPDATE source_statement SET statement_text=?,scope=? WHERE statement_id='S-BENCH-UPDATE-01'",
                   ('Freshness marker after committed source update.', 'benchmark update check'))
    writer.commit(); writer.close()
    with readonly(path) as db:
        after_commit_token = source_token(db)
        freshness = api_search(db, {'term': 'freshness marker', 'mode': 'auto', 'page_size': 10})
        freshness_index = (freshness.get('sources') or [{}])[0].get('index')
        updated_hits = [row['id'] for row in freshness.get('matches', [])]
        refresh_started = time.perf_counter()
        refreshed = build_index(path)
        refresh_seconds = time.perf_counter() - refresh_started
        refreshed_search = api_search(db, {'term': 'freshness marker', 'mode': 'auto', 'page_size': 10})
        refreshed_ids = [row['id'] for row in refreshed_search.get('matches', [])]
        old_after_refresh = api_search(db, {'term': 'legacy valve calibration', 'mode': 'auto', 'page_size': 10})
        old_ids = [row['id'] for row in old_after_refresh.get('matches', [])]
    return {'corpus': {'path': str(path), 'rows': count, 'source_bytes': path.stat().st_size,
                       'source_build_seconds': generation['seconds'], 'schema': 'kb/schema.sql + kb/ontology.sql'},
            'index': {'path': str(index_path), 'build_status': build.get('status'),
                      'documents_changed': build.get('changed_documents'), 'build_seconds': index_build_seconds,
                      'bytes_after_build': index_size, 'sqlite_page_bytes': storage_bytes(index_path),
                      'unchanged_status': unchanged.get('status'), 'unchanged_build_seconds': unchanged_seconds,
                      'source_token_stable_during_build': source_before == source_after_index,
                      'source_stat_before_build': {'bytes': before_stat.st_size, 'mtime_ns': before_stat.st_mtime_ns}},
            'search': {'indexed': indexed, 'fallback': fallback, 'pagination': pagination,
                       'first_result_definition': 'search_kbs page_size=1 response time; page10 total is page_size=10 response time'},
            'freshness_update': {'source_token_changed_after_commit': after_commit_token != source_after_index,
                                 'stale_query_index_state': freshness_index,
                                 'stale_query_ids': updated_hits,
                                 'refresh_status': refreshed.get('status'),
                                 'refresh_changed_documents': refreshed.get('changed_documents'),
                                 'refresh_seconds': refresh_seconds,
                                 'updated_query_index_state': (refreshed_search.get('sources') or [{}])[0].get('index'),
                                 'updated_query_ids': refreshed_ids,
                                 'old_query_ids_after_refresh': old_ids},
            'peak_rss_bytes': peak_rss_bytes(),
            'peak_rss_scope': 'worker process high-water mark including schema, source generation, FTS5 build, refresh, fallback, and indexed API queries'}


def real_cases(db):
    row = db.execute("SELECT statement_id,statement_text FROM source_statement WHERE length(statement_text)>=20 ORDER BY statement_id LIMIT 1").fetchone()
    if row is None:
        return []
    ident, text = row['statement_id'], row['statement_text']
    import re
    all_words = [match.group(0) for match in re.finditer(r"[^\W_]+", text, re.UNICODE)]
    words = [word for word in all_words if len(word) >= 4]
    if not words:
        words = [ident]
    phrase_pair = next((all_words[i:i + 2] for i in range(len(all_words) - 1)
                        if len(all_words[i]) >= 4 and len(all_words[i + 1]) >= 3), all_words[:2])
    phrase = ' '.join(phrase_pair) if phrase_pair else words[0]
    multiword = ' '.join(dict.fromkeys(words[:3]))
    typo_word = next((word for word in words if len(word) >= 6), words[0])
    pos = len(typo_word) // 2
    wrong = 'x' if typo_word[pos].casefold() != 'x' else 'z'
    typo = typo_word[:pos] + wrong + typo_word[pos + 1:]
    alias = db.execute('SELECT label,statement_id FROM term_alias WHERE length(label)>=4 ORDER BY label,statement_id LIMIT 1').fetchone()
    cases = [
        {'name': 'identifier', 'mode': 'exact', 'term': ident, 'relevant': [ident]},
        {'name': 'phrase', 'mode': 'phrase', 'term': phrase, 'relevant': [ident]},
        {'name': 'multiword', 'mode': 'auto', 'term': multiword, 'relevant': [ident]},
        {'name': 'typo', 'mode': 'typo', 'term': typo, 'relevant': [ident]},
        {'name': 'substring', 'mode': 'substring', 'term': typo_word[1:min(7, len(typo_word))], 'relevant': [ident]},
        {'name': 'wildcard', 'mode': 'wildcard', 'term': typo_word[:max(3, len(typo_word)//2)] + '*', 'relevant': [ident]},
        {'name': 'negative', 'mode': 'auto', 'term': 'zzqvnonexistenttoken', 'relevant': []},
    ]
    if alias:
        cases.insert(3, {'name': 'alias', 'mode': 'exact', 'term': alias['label'], 'relevant': [alias['statement_id']]})
    cases.append({'name': '_pagination_term', 'term': words[0]})
    return cases


def run_real(path, repeats, fallback_repeats):
    from search_index import _cache_path, build_index, _source_token
    if not path.is_file():
        return {'path': str(path), 'status': 'unavailable'}
    cache = Path(os.environ['XDG_CACHE_HOME'])
    cache.mkdir(parents=True, exist_ok=True)
    index_path = _cache_path(path)
    index_path.unlink(missing_ok=True)
    before = path.stat()
    with readonly(path) as db:
        layers, tools = __import__('mcp_catalog').capabilities(db)
        cases = real_cases(db)
        search_cases = [case for case in cases if not case['name'].startswith('_')]
        pagination_term = next((case['term'] for case in cases if case['name'] == '_pagination_term'), 'the')
        source_token_before = _source_token(db)
        count = db.execute('SELECT count(*) FROM source_statement').fetchone()[0]
        fallback = fallback_baseline(db, search_cases, fallback_repeats)
        build_started = time.perf_counter()
        build = build_index(path)
        build_seconds = time.perf_counter() - build_started
        indexed = query_samples(db, search_cases, repeats)
        pagination = page_check(db, pagination_term)
        token_after = _source_token(db)
        current_started = time.perf_counter()
        current = build_index(path)
        current_seconds = time.perf_counter() - current_started
    after = path.stat()
    return {'path': str(path), 'read_only': True, 'layers': layers, 'catalog_tools': tools,
            'source_rows': count, 'source_bytes_before': before.st_size, 'source_bytes_after': after.st_size,
            'source_mtime_unchanged': before.st_mtime_ns == after.st_mtime_ns,
            'source_token_unchanged': source_token_before == token_after,
            'index': {'path': str(index_path), 'status': build.get('status'),
                      'documents_changed': build.get('changed_documents'), 'build_seconds': build_seconds,
                      'bytes': index_path.stat().st_size, 'sqlite_page_bytes': storage_bytes(index_path),
                      'unchanged_status': current.get('status'), 'unchanged_build_seconds': current_seconds},
            'search': {'indexed': indexed, 'fallback': fallback, 'pagination': pagination,
                       'first_result_definition': 'search_kbs page_size=1 response time; page10 total is page_size=10 response time'},
            'peak_rss_bytes': peak_rss_bytes(),
            'peak_rss_scope': 'worker process high-water mark including read-only KB index build and API queries'}


def worker(args):
    os.environ['XDG_CACHE_HOME'] = str(args.cache_root)
    args.cache_root.mkdir(parents=True, exist_ok=True)
    if args.worker == 'synthetic':
        result = build_and_run_synthetic(args.synthetic_db, args.rows, args.repeats,
                                         args.fallback_repeats, args.rebuild_synthetic)
    elif args.worker == 'existing':
        result = run_real(args.existing_db, args.repeats, args.fallback_repeats)
    else:
        raise ValueError('worker must be synthetic or existing')
    print(json.dumps(result, indent=2, ensure_ascii=False))


def run_worker(script, worker_args, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('benchmark total runtime limit reached')
    command = [sys.executable, '-B', str(script), *map(str, worker_args)]
    try:
        process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                                  timeout=remaining, check=False)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f'benchmark worker exceeded {remaining:.1f} s') from exc
    if process.returncode:
        raise RuntimeError(process.stderr.strip() or process.stdout.strip() or 'benchmark worker failed')
    return json.loads(process.stdout)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int, default=1_000_000)
    parser.add_argument('--synthetic-db', type=Path, default=DEFAULT_ROOT / 'synthetic-1m.sqlite3')
    parser.add_argument('--cache-root', type=Path, default=DEFAULT_ROOT / 'cache')
    parser.add_argument('--existing', type=Path, action='append', default=None,
                        help='read-only packaged SQLite KB; defaults to controlled-language/ontology.sqlite3')
    parser.add_argument('--out', type=Path, default=DEFAULT_ROOT / 'result.json')
    parser.add_argument('--repeats', type=int, default=5)
    parser.add_argument('--fallback-repeats', type=int, default=1)
    parser.add_argument('--max-runtime-seconds', type=float, default=1800,
                        help='wall-clock limit shared by all isolated benchmark workers')
    parser.add_argument('--reuse-synthetic', action='store_true', help='reuse an existing fixture with the requested row count')
    parser.add_argument('--worker', choices=('synthetic', 'existing'), help=argparse.SUPPRESS)
    parser.add_argument('--existing-db', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--worker-cache', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        args.cache_root = args.worker_cache
        args.synthetic_db = args.synthetic_db.resolve()
        if args.worker == 'existing':
            args.existing_db = args.existing_db.resolve()
        args.rebuild_synthetic = not args.reuse_synthetic
        worker(args)
        return
    if not 10 <= args.rows <= 1_000_000 or not 1 <= args.repeats <= 25 or not 1 <= args.fallback_repeats <= 3:
        parser.error('rows must be 10..1,000,000; repeats 1..25; fallback repeats 1..3')
    if not 30 <= args.max_runtime_seconds <= 7200:
        parser.error('max-runtime-seconds must be 30..7200')
    existing = args.existing if args.existing is not None else ([DEFAULT_REAL_KB] if DEFAULT_REAL_KB.is_file() else [])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.synthetic_db.parent.mkdir(parents=True, exist_ok=True)
    args.cache_root.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + args.max_runtime_seconds
    synthetic = run_worker(Path(__file__), ['--worker', 'synthetic', '--rows', args.rows,
        '--synthetic-db', args.synthetic_db, '--repeats', args.repeats,
        '--fallback-repeats', args.fallback_repeats, '--max-runtime-seconds', args.max_runtime_seconds,
        '--worker-cache', args.cache_root / 'synthetic', *(['--reuse-synthetic'] if args.reuse_synthetic else [])], deadline)
    existing_results = []
    for i, path in enumerate(existing):
        existing_results.append(run_worker(Path(__file__), ['--worker', 'existing', '--existing-db', path,
            '--synthetic-db', args.synthetic_db, '--repeats', args.repeats,
            '--fallback-repeats', args.fallback_repeats, '--max-runtime-seconds', args.max_runtime_seconds,
            '--worker-cache', args.cache_root / f'existing-{i}'], deadline))
    result = {'schema_version': 1, 'benchmark': 'production catalog search_kbs page API',
              'repeats': args.repeats, 'fallback_repeats': args.fallback_repeats,
              'max_runtime_seconds': args.max_runtime_seconds,
              'source_query_deadline_seconds': 30,
              'synthetic': synthetic, 'existing_read_only': existing_results,
              'limitations': ['precision@10 uses only the explicit judged IDs; filler relevance is not inferred',
                              'page_size=1 API return time measures the first-result response; page_size=10 measures total page response',
                              'peak RSS is a per-worker high-water mark, including fixture/index build for the synthetic worker']}
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()

"""Scale suite: more records, more readers, more workers, a writer beside readers, arrivals above the capacity, and stopped work."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

from harness.benchmark.model import Comparison, Observation, Variant
from harness.benchmark.suite import ROOT, Suite
from harness.benchmark.suites import _knowledge as kb
from kb.database import open_database

TOKENS = [f'w{n}' for n in range(0, 997, 50)]       # 20 queries; each word occurs in one of 997 records
READERS, WORKERS = (1, 2, 4, 8), (1, 2, 4)


def row(number):
    return dict(id=f'REC-{number:07d}', text=f'Record {number} of the part w{number % 997} in the hall h{number % 13} .')


def scan(db, token):
    return [found[0] for found in db.execute('SELECT statement_id FROM source_statement WHERE statement_text LIKE ? ORDER BY 1', (f'% {token} %',))]


def indexed(db, token, deadline=None):
    """Every record of the word index for one word, page by page. A stop before the end is an error."""
    import search_index

    found = []
    while True:
        rows, state = search_index.search(db, 'records', dict(term=token, mode='phrase', kinds=['statement'], page_size=500, offset=len(found)),
                                          deadline)
        found += [item['id'] for item in rows]
        if state['index'] != 'ready':
            raise RuntimeError(f'the index gives no complete answer: {state["index"]}')
        if not state['has_more']:
            return sorted(found)


def expected(count, token):
    return [f'REC-{number:07d}' for number in range(int(token[1:]), count, 997)]


def percentiles(values):
    return {f'p{share}': kb.percentile(values, share) for share in (50, 95, 99)}


def rss():
    """Resident memory of this process in bytes, or None."""
    done = subprocess.run(['ps', '-o', 'rss=', '-p', str(os.getpid())], capture_output=True, text=True)
    return int(done.stdout) * 1024 if done.returncode == 0 and done.stdout.strip() else None


def reader(path, count, queries, start, method):
    """Child process: run queries after the common start time and print the latencies, the wrong answers and the errors."""
    kb.paths()
    times, wrong, errors, odd = [], 0, [], 0
    with closing(kb.readonly(path)) as db:
        time.sleep(max(0, start - time.time()))
        began = time.time()
        for number in range(queries):
            token, started = TOKENS[number % len(TOKENS)], time.perf_counter()
            try:
                if method == 'pairs':       # the writer adds two records in one transaction
                    odd += db.execute("SELECT count(*) FROM source_statement WHERE statement_id LIKE 'NEW-%'").fetchone()[0] % 2
                    found = [name for name in scan(db, token) if not name.startswith('NEW-')]
                else:
                    found = indexed(db, token)
                wrong += found != expected(count, token)
            except (sqlite3.Error, RuntimeError) as error:
                errors.append(f'{type(error).__name__}: {error}')
            times.append(time.perf_counter() - started)
    print(json.dumps(dict(began=began, ended=time.time(), times=times, wrong=wrong, errors=errors, odd=odd)))


def writer(path, pairs, start):
    """Child process: add two records in each transaction and print the latencies and the errors."""
    kb.paths()
    times, errors = [], []
    with closing(open_database(path, wait=5)) as db:
        time.sleep(max(0, start - time.time()))
        for number in range(pairs):
            started = time.perf_counter()
            try:
                with db:
                    kb.add_statements(db, [dict(id=f'NEW-{number:06d}-{side}', text=f'New record {number} side {side}') for side in 'ab'])
            except sqlite3.Error as error:
                errors.append(f'{type(error).__name__}: {error}')
            times.append(time.perf_counter() - started)
    print(json.dumps(dict(times=times, errors=errors)))


def children(calls):
    """Run functions of this module in child processes at the same time. Return their JSON output."""
    code = 'import json,sys; from harness.benchmark.suites import scale; getattr(scale, sys.argv[1])(*json.loads(sys.argv[2]))'
    running = [subprocess.Popen([sys.executable, '-B', '-c', code, name, json.dumps(args)], cwd=ROOT, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True) for name, args in calls]
    results = []
    for process in running:
        output, error = process.communicate(timeout=300)
        if process.returncode:
            raise RuntimeError(f'a child process failed: {error[-500:]}')
        results.append(json.loads(output))
    return results


class Scale(Suite):
    id = 'scale'
    title = 'Scale, contention and stability'
    question = 'How do the time, the memory and the correct answers change with more records, more readers and more workers?'
    variants = (
        Variant('scan', 'Read of every record', 'SQL LIKE over all records.', dict(method='scan', readers=1)),
        Variant('index', 'Word index', 'search_index.search with a ready index.', dict(method='index', readers=1)),
        *(Variant(f'readers-{n}', f'{n} readers', f'{n} processes share a fixed count of indexed queries.', dict(method='index', readers=n)) for n in READERS),
        *(Variant(f'workers-{n}', f'{n} workers', f'pdf_pages.py --jobs {n}', dict(workers=n)) for n in WORKERS))
    comparisons = (
        Comparison('index-against-scan', 'From which record count does the word index save time?', 'scan', 'index',
                   ['scale.latency_p50', 'scale.latency_p95', 'scale.latency_p99', 'outcome.correct_answers'], ['method']),
        *(Comparison(f'{n}-readers-against-one', f'What does the work of {n} readers give?', 'readers-1', f'readers-{n}',
                     ['scale.throughput', 'scale.latency_p99', 'scale.errors', 'scale.fairness'], ['readers']) for n in READERS[1:]),
        *(Comparison(f'{n}-workers-against-one', f'What does the work of {n} workers save?', 'workers-1', f'workers-{n}',
                     ['time.run', 'outcome.correct_answers'], ['workers']) for n in WORKERS[1:]))
    metrics = (
        *(kb.metric(f'scale.latency_p{share}', f'Latency, percentile {share}', 'How long does one query take, with every page of its result?', 's',
                    'duration', 'lower', f'percentile {share} of the query times of one attempt, linear interpolation', point='timer around each query',
                    resolution='1 us', bias='99 % of few queries is near the maximum; the evidence file holds each value') for share in (50, 95, 99)),
        kb.metric('scale.throughput', 'Throughput', 'How many queries does the group of readers finish in one second?', 'queries/s', 'score', 'higher',
                  'finished queries / seconds from the first start to the last end'),
        kb.metric('scale.errors', 'Errors and timeouts', 'How many operations fail?', 'operations', 'count', 'lower', 'count of failed operations'),
        kb.metric('scale.fairness', 'Slowest and fastest reader', 'Does one reader wait longer than the others?', 'share (0 to 1)', 'rate', 'higher',
                  'shortest reader time / longest reader time', 'shortest time', 'longest time'),
        kb.metric('scale.index_build_s', 'Index build', 'How long does the index build take?', 's', 'duration', 'lower', 'time of build_index',
                  resolution='1 us'),
        kb.metric('scale.index_bytes', 'Index size', 'How large is the index?', 'bytes', 'size', 'lower', 'size of the index file'),
        kb.metric('scale.break_even_queries', 'Queries that repay the index', 'After how many queries does the index save time?', 'queries', 'count',
                  'lower', 'build seconds / (mean scan seconds - mean index seconds), rounded up; null without an advantage',
                  'build seconds', 'seconds saved by one query'),
        kb.metric('scale.memory_growth', 'Memory growth', 'How much does the memory grow over repeated queries?', 'bytes', 'size', 'lower',
                  'resident memory after the last query - resident memory after the first 200 queries', point='ps, resident set size'),
        kb.metric('scale.queue_depth', 'Longest queue', 'How many arrived queries wait at the same time?', 'queries', 'count', 'lower',
                  'maximum of arrived queries - finished queries'),
        kb.metric('scale.inconsistent_reads', 'Inconsistent reads', 'How many reads see half of a transaction?', 'reads', 'count', 'lower',
                  'reads with an odd count of the records that the writer adds in pairs'),
        kb.metric('scale.left_files', 'Files that stay', 'How many temporary files stay after stopped work and a new build?', 'files', 'count', 'lower',
                  'files of the cache folder that are not the index'))
    repetitions = {'standard': 3, 'full': 5}
    warmups = {'standard': 0, 'full': 0}
    parallel_safe = False

    def cases(self, profile):
        def add(ident, title, spec, reason, profiles=kb.FIXED, scoring='Each query gives exactly the known records, and no operation fails.'):
            rows.append(kb.case(ident, title, 'Measure the change of time and memory, and find an answer that changes under load.',
                                'Answer each query with every record that holds the word.', spec, dict(wrong=0, errors=0), scoring, reason,
                                profiles=profiles, size=dict(records=spec['count']), timeout_s=900, task_group=spec['kind']))
        rows = []
        for count in (1000, 10000, 100000):
            add(f'records-{count}', f'{count} records', dict(kind='lookup', count=count, rounds=5),
                'The scan time grows with the records. The build cost of the index needs enough queries.',
                kb.ALL if count == 1000 else kb.FIXED if count == 10000 else kb.FULL)
        if profile == 'quick':
            return rows
        add('readers', 'Readers at the same time', dict(kind='readers', count=10000, queries=480),
            'Several sessions read one knowledge base. The count of queries stays the same.')
        add('writer-beside-readers', 'One writer and four readers', dict(kind='writer', count=10000, queries=60, pairs=200),
            'A build writes records during the work of the readers.', scoring='Each reader gives the known records, sees no half transaction and no error.')
        for share in (50, 150):
            add(f'arrivals-{share}', f'Arrivals at {share} % of the capacity', dict(kind='arrivals', count=10000, share=share, queries=300),
                'The time from the arrival of a query to its answer includes the wait. A closed loop hides this wait.')
        add('repeated-queries', 'Repeated queries in one process', dict(kind='memory', count=10000, queries=2000 if profile == 'full' else 1000),
            'A server process runs for days. Memory that grows with each query stops it.')
        add('expired-deadline', 'Query after its deadline', dict(kind='deadline', count=10000),
            'A query without time must show that its answer is not complete.', scoring='The answer is complete, or the state names the stop.')
        add('stopped-index-build', 'Index build that stops', dict(kind='stopped-build', count=30000),
            'The next build must complete, give correct answers and leave no other file.')
        add('page-extraction', 'Workers of the page extraction', dict(kind='workers', count=0, files=12, pages=20),
            'More workers must lose or exchange no page.', scoring='Each page of each file starts with the known words of this file and page.')
        return rows

    def variants_of(self, case):
        kind = case.input['kind']
        names = {'lookup': ('scan', 'index'), 'readers': [f'readers-{n}' for n in READERS], 'workers': [f'workers-{n}' for n in WORKERS]}
        return [item for item in self.variants if item.id in names.get(kind, ('scan',) if kind == 'writer' else ('index',))]

    def prerequisites(self, case, variant):
        return ['the program pdftotext is absent'] if case.input['kind'] == 'workers' and not shutil.which('pdftotext') else []

    def prepare(self, ctx, case):
        if case.input['kind'] == 'workers':
            from harness.benchmark.suites.evidence import pdf_bytes

            entries = []
            for number in range(case.input['files']):
                path = ctx.shared / f'file-{number}.pdf'
                path.write_bytes(pdf_bytes([[dict(x=60, y=720, size=9, lines=[f'File {number} page {page} line {line} holds invented words of the case.'
                                                                             for line in range(50)])] for page in range(case.input['pages'])]))
                entries.append(json.dumps(dict(id=path.stem, path=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest())))
            (ctx.shared / 'sources.jsonl').write_text('\n'.join(entries) + '\n', encoding='utf-8')
        else:
            kb.build_statements(ctx.shared / 'records.sqlite3', (row(number) for number in range(case.input['count'])))

    def setup(self, ctx, case, variant):
        kb.paths()
        if case.input['kind'] == 'workers':
            return None
        path = ctx.folder / 'records.sqlite3'       # an own file gives an own index and a build in each attempt
        shutil.copyfile(ctx.shared / 'records.sqlite3', path)
        if variant.id != 'scan' and case.input['kind'] != 'stopped-build':
            import search_index

            started = time.perf_counter()
            search_index.build_index(path)
            self.built = time.perf_counter() - started
            ctx.observe('scale.index_build_s', self.built, method='timer around build_index')
            ctx.observe('scale.index_bytes', Path(search_index._cache_path(path)).stat().st_size, method='size of the file')
        return path

    def run(self, ctx, case, variant, path):
        spec, kind = case.input, case.input['kind']
        result = getattr(self, kind.replace('-', '_'))(ctx, spec, variant, path)
        times = result.pop('times', None)
        if times:
            for name, value in percentiles(times).items():
                ctx.observe(f'scale.latency_{name}', value, state='computed', method='linear interpolation')
            result['queries'] = len(times)
            result['latencies'] = ctx.evidence(f'latencies-{ctx.phase}-{ctx.repetition}.json', json.dumps(times))
        return result

    @staticmethod
    def timed(call, count, queries):
        times, wrong = [], 0
        for number in range(queries):
            token, started = TOKENS[number % len(TOKENS)], time.perf_counter()
            found = call(token)
            times.append(time.perf_counter() - started)
            wrong += found != expected(count, token)
        return times, wrong

    def lookup(self, ctx, spec, variant, path):
        count, queries = spec['count'], spec['rounds'] * len(TOKENS)
        with closing(kb.readonly(path)) as db:
            if variant.id == 'scan':
                times, wrong = self.timed(lambda token: scan(db, token), count, queries)
                return dict(times=times, wrong=wrong, errors=0)
            times, wrong = self.timed(lambda token: indexed(db, token), count, queries)
            slow, _ = self.timed(lambda token: scan(db, token), count, queries)      # same process and file
        saved = (sum(slow) - sum(times)) / queries
        if saved > 0:
            ctx.observe('scale.break_even_queries', int(self.built / saved) + 1, state='computed', method='build seconds / saved seconds')
        else:
            ctx.missing('scale.break_even_queries', 'the index saves no time at this record count')
        return dict(times=times, wrong=wrong, errors=0)

    def readers(self, ctx, spec, variant, path):
        count = variant.settings['readers']
        start = time.time() + 1 + 0.1 * count
        rows = children([('reader', [str(path), spec['count'], spec['queries'] // count, start, 'index'])] * count)
        return self.together(ctx, rows)

    @staticmethod
    def together(ctx, rows):
        times, spans = [value for item in rows for value in item['times']], [item['ended'] - item['began'] for item in rows]
        errors = sum(len(item['errors']) for item in rows)
        ctx.observe('scale.throughput', (len(times) - errors) / (max(item['ended'] for item in rows) - min(item['began'] for item in rows)),
                    state='computed', method='queries / seconds')
        ctx.rate('scale.fairness', min(spans), max(spans), method='reader times')
        ctx.observe('scale.errors', errors, method='counter of the child processes')
        return dict(times=times, wrong=sum(item['wrong'] for item in rows), errors=errors, messages=sorted({text for item in rows for text in item['errors']}))

    def writer(self, ctx, spec, variant, path):
        start = time.time() + 1.5
        *readers, written = children([('reader', [str(path), spec['count'], spec['queries'], start, 'pairs'])] * 4
                                     + [('writer', [str(path), spec['pairs'], start])])
        result = self.together(ctx, readers)
        half = sum(item['odd'] for item in readers)
        ctx.observe('scale.inconsistent_reads', half, method='count of records in each read')
        with closing(open_database(path)) as db:
            stored, state = db.execute("SELECT count(*) FROM source_statement WHERE statement_id LIKE 'NEW-%'").fetchone()[0], db.execute('PRAGMA integrity_check').fetchone()[0]
        errors = result['errors'] + len(written['errors'])
        return dict(result, errors=errors, messages=result['messages'] + sorted(set(written['errors'])), wrong=result['wrong'] + half,
                    stored=stored, stored_as_written=stored == 2 * (spec['pairs'] - len(written['errors'])), integrity=state,
                    writer_latency=percentiles(written['times']))

    def arrivals(self, ctx, spec, variant, path):
        with closing(kb.readonly(path)) as db:
            sample, _ = self.timed(lambda token: indexed(db, token), spec['count'], 100)
            gap = kb.percentile(sample, 50) * 100 / spec['share']
            began, times, wrong, depth = time.perf_counter(), [], 0, 0
            for number in range(spec['queries']):
                arrival, token = began + number * gap, TOKENS[number % len(TOKENS)]
                while time.perf_counter() < arrival:
                    pass
                wrong += indexed(db, token) != expected(spec['count'], token)
                now = time.perf_counter()
                times.append(now - arrival)
                depth = max(depth, min(spec['queries'], int((now - began) / gap) + 1) - number - 1)
        ctx.observe('scale.queue_depth', depth, method='schedule of the arrivals and end of each query')
        return dict(times=times, wrong=wrong, errors=0, arrivals_per_second=1 / gap)

    def memory(self, ctx, spec, variant, path):
        with closing(kb.readonly(path)) as db:
            first, wrong = self.timed(lambda token: indexed(db, token), spec['count'], 200)
            before = rss()
            rest, more = self.timed(lambda token: indexed(db, token), spec['count'], spec['queries'] - 200)
            after = rss()
        if before is None or after is None:
            ctx.missing('scale.memory_growth', 'the program ps gives no resident memory')
        else:
            ctx.observe('scale.memory_growth', after - before, method='ps, resident set size')
        return dict(times=first + rest, wrong=wrong + more, errors=0, first_half=percentiles(rest[:len(rest) // 2]), second_half=percentiles(rest[len(rest) // 2:]))

    def deadline(self, ctx, spec, variant, path):
        import search_index

        with closing(kb.readonly(path)) as db:
            try:
                rows, state = search_index.search(db, 'records', dict(term='part', kinds=['statement'], page_size=500), time.monotonic() - 1)
            except Exception as error:
                return dict(wrong=0, errors=0, stop=f'{type(error).__name__}: {error}')
        hidden = len(rows) < 500 and state['index'] == 'ready' and not state['has_more']
        return dict(wrong=int(hidden), errors=0, stop=f'{state["index"]}, has_more {state["has_more"]}, {len(rows)} records')

    def stopped_build(self, ctx, spec, variant, path):
        import search_index

        target = Path(search_index._cache_path(path))
        before = {item.name for item in target.parent.glob('*')} if target.parent.exists() else set()
        code = 'import sys; sys.path.insert(0, sys.argv[1]); import search_index; from pathlib import Path; search_index.build_index(Path(sys.argv[2]))'
        process = subprocess.Popen([sys.executable, '-B', '-c', code, str(ROOT / 'kb'), str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 60
        while process.poll() is None and time.monotonic() < end:
            if target.exists() and target.stat().st_size:
                break
            time.sleep(0.002)
        process.kill()
        process.wait()
        left = sorted(item.name for item in target.parent.glob('*') if item.name not in before)
        ready = target.exists()
        with closing(kb.readonly(path)) as db:
            try:
                early = int(indexed(db, TOKENS[0]) != expected(spec['count'], TOKENS[0]))
            except (sqlite3.Error, RuntimeError):
                early = 0           # the state shows that the index is not ready
        with ctx.time('build-after-stop'):
            search_index.build_index(path)
        with closing(kb.readonly(path)) as db:
            times, wrong = self.timed(lambda token: indexed(db, token), spec['count'], len(TOKENS))
        stay = [item.name for item in target.parent.glob('*') if item.name not in before and item.name != target.name and not item.name.endswith('.lock')]
        ctx.observe('scale.left_files', len(stay), method='list of the cache folder')
        return dict(times=times, wrong=wrong + early, errors=0, exit_code=process.returncode, index_after_the_stop=ready,
                    files_after_the_stop=len(left), files_that_stay=len(stay))

    def workers(self, ctx, spec, variant, path):
        out = ctx.folder / f'out-{ctx.repetition}'
        shutil.rmtree(out, ignore_errors=True)
        with ctx.time('extract'):
            done = ctx.launch([sys.executable, '-B', ROOT / 'kb/pdf_pages.py', '--sources', ctx.shared / 'sources.jsonl', '--out', out,
                               '--jobs', variant.settings['workers']], timeout=600)
        files = sorted((out / 'pages').glob('*.jsonl'))
        good = sum(json.loads(line)['text'].split()[:5] == ['File', path.stem.split('-')[1], 'page', str(number), 'line']
                   for path in files for number, line in enumerate(path.read_text(encoding='utf-8').splitlines()))
        return dict(errors=int(done.returncode != 0), wrong=spec['files'] * spec['pages'] - good,
                    content=hashlib.sha256(b''.join(path.read_bytes() for path in files)).hexdigest())

    def score(self, ctx, case, variant, output):
        checks = [('answers that differ from the known records', output['wrong'] == 0, 0, output['wrong']),
                  ('failed operations', output['errors'] == 0, 0, [output['errors'], output.get('messages', [])])]
        if case.input['kind'] == 'writer':
            checks += [('stored transactions', output['stored_as_written'], True, output['stored']), ('integrity', output['integrity'] == 'ok', 'ok', output['integrity'])]
        if case.input['kind'] == 'stopped-build':
            checks.append(('files that stay', output['files_that_stay'] == 0, 0, output['files_that_stay']))
        return kb.verdict(checks, [] if case.input['kind'] in ('readers', 'writer') else [Observation('scale.errors', output['errors'])])


SUITES = [Scale()]

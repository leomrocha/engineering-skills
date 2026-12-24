"""Search suite: seven ways to search answer the same queries on the same records with judged relevance."""
import json
import time

from harness.benchmark.model import Comparison, Failure, Observation, Score, Variant, digest
from harness.benchmark.suite import CASES, Suite
from harness.benchmark.suites import _knowledge as kb

CORPUS = CASES / 'search/corpus.json'
PAGE = 10
OBJECTS = ('conveyor', 'ladder', 'curtain wall', 'lamp post', 'fence', 'paint booth', 'crane hook', 'forklift', 'silo',
           'greenhouse', 'elevator door', 'playground slide', 'printer', 'bicycle rack', 'water tank', 'chimney')
ACTIONS = ('inspection', 'cleaning', 'load test', 'repainting', 'storage', 'transport', 'labelling', 'disposal')
CONDITIONS = ('at ambient temperature', 'after the winter', 'before delivery', 'under wind load', 'during the night shift')
WORD_VARIANTS = ('exact', 'scan', 'words', 'question', 'product')


def other_records(count):
    """Records about other subjects. No query of the suite asks about one of these objects."""
    for number in range(count):
        thing, action = OBJECTS[number % len(OBJECTS)], ACTIONS[number // 3 % len(ACTIONS)]
        condition = CONDITIONS[number // 7 % len(CONDITIONS)]
        yield dict(id=f'OTHER-{number:07d}', scope='site services',
                   text=f'Plan the {action} of the {thing} {condition}. Write entry {number} with date and pressure into the log.')


def read(call, words):
    """First page, then every page. Return the ranking, the times and the stop."""
    started = time.perf_counter()
    first = call(PAGE, 0)
    first_s = time.perf_counter() - started
    order, offset, pages = list(first[0]), PAGE, 1
    more, stop = first[1], first[2]
    while more:
        rows, more, stop = call(words, offset)
        order += rows
        offset += words
        pages += 1
    return dict(order=order, first_s=first_s, complete_s=time.perf_counter() - started, pages=pages, stop=stop)


class Search(Suite):
    id = 'search'
    title = 'Search methods on judged queries'
    question = 'Which search method finds the relevant records, and what does each method cost?'
    variants = (
        Variant('exact', 'Exact lookup', 'Identifier or stored name, equal to the query.', dict(method='exact')),
        Variant('scan', 'Scan', 'Read each record; every word of the query must occur in it. Order: identifier.', dict(method='scan')),
        Variant('words', 'Word index', 'Full-text index of the product with every word of the query.', dict(method='words')),
        Variant('question', 'Question search', 'Full-text index of the product with any subject word of the query.',
                dict(method='question')),
        Variant('product', 'Product search', 'The search that a client of the product calls, without a mode.', dict(method='product')),
        Variant('vector', 'Vector search', 'Similarity of the local model multilingual-small with every record compared.',
                dict(method='vector', model=kb.MODEL)),
        Variant('joined', 'Joined search', 'The product search with words and vectors together.',
                dict(method='joined', model=kb.MODEL)))
    comparisons = tuple(Comparison(
        f'{new}-against-{old}', f'Does the method {new} find more relevant records than the method {old}, and at which time?',
        old, new, ['search.recall_at_10', 'search.ndcg', 'retrieval.reciprocal_rank', 'search.first_page_s',
                   'search.complete_s', 'memory.peak_tree', 'search.index_build_s'], ['search method'],
        note='Identical queries, records and judgments. Read the build cost beside the query time.')
        for old, new in (('scan', 'words'), ('words', 'question'), ('words', 'product'), ('words', 'vector'),
                         ('words', 'joined'), ('vector', 'joined'), ('exact', 'product')))
    metrics = (
        kb.metric('search.recall_at_10', 'Recall in the first 10 records', 'How many judged records stand in the first 10?',
                  'share (0 to 1)', 'rate', 'higher', 'mean over queries of relevant records in the first 10 / relevant records',
                  'relevant records in the first 10', 'relevant records', source='trec-eval'),
        kb.metric('search.ndcg', 'Graded ranking', 'Do the records of level 2 stand before the records of level 1?',
                  'nDCG (0 to 1)', 'score', 'higher', 'mean over queries of DCG / ideal DCG, gain = level / log2(rank + 1)',
                  source='trec-eval'),
        kb.metric('search.false_absence', 'False declarations of absence', 'How many queries with a relevant record gave a '
                  'complete and empty result?', 'queries', 'count', 'lower', 'count of queries'),
        kb.metric('search.unrelated_records', 'Records for a subject that no record holds', 'How many records does a query '
                  'without a relevant record return on its first page?', 'records', 'count', 'lower', 'sum over the queries'),
        kb.metric('search.first_page_s', 'Time to the first page', 'How long does a caller wait for 10 records?', 's',
                  'duration', 'lower', 'median over the queries of the time of the first page', point='perf_counter around the call',
                  resolution='clock of the system'),
        kb.metric('search.complete_s', 'Time to the complete result', 'How long does a caller wait for every page?', 's',
                  'duration', 'lower', 'median over the queries of the time of all pages', point='perf_counter around the calls',
                  resolution='clock of the system'),
        kb.metric('search.index_build_s', 'Index build', 'How long does the build of the index take?', 's', 'duration', 'lower',
                  'end - start', point='perf_counter around the build', resolution='clock of the system'),
        kb.metric('search.index_bytes', 'Index size', 'How many bytes does the index use?', 'bytes', 'size', 'lower',
                  'size of the index file', point='file size after the build'))
    repetitions = {'standard': 2, 'full': 3}

    def cases(self, profile):
        corpus = json.loads(CORPUS.read_text(encoding='utf-8'))
        plans = {'quick': [(1000, '', ['development'])], 'standard': [(1000, '', ['development', 'held-out'])],
                 'full': [(1000, '', ['development', 'held-out']), (20000, '', ['development']),
                          (300, '-meaning', ['development', 'held-out'])]}[profile]
        rows = []
        for count, mark, splits in plans:
            for group in corpus['groups']:
                for split in splits:
                    if profile == 'quick' and group['id'] not in ('identifier', 'words', 'absent'):
                        continue
                    queries = group[split.replace('-', '_')]
                    rows.append(kb.case(
                        f'{group["id"]}-{split}-{count}{mark}', f'{group["title"]}, {count} other records',
                        f'Compare the search methods for this kind of query: {group["title"].lower()}.',
                        'Return the records that answer each query, best first.',
                        dict(queries=[dict(query_id=row['query_id'], text=row['text']) for row in queries], other=count,
                             vectors=bool(mark)),
                        {row['query_id']: row['qrels'] for row in queries},
                        'Each record of level 2 stands in the first 10 records. A query without a relevant record gives no '
                        'record. The measures use the complete ranking.', corpus['judgments'], split=split,
                        domain='mechanical engineering', kind='local-model' if mark else 'deterministic',
                        profiles=kb.FULL if mark or count > 1000 else kb.ALL if group['id'] in ('identifier', 'words', 'absent')
                        and split == 'development' else kb.FIXED,
                        input_files={'benchmarks/cases/search/corpus.json': digest(CORPUS.read_bytes())},
                        size=dict(records=count + len(corpus['records']), queries=len(queries)), timeout_s=300,
                        task_group=group['id']))
        return rows

    def variants_of(self, case):
        return [row for row in self.variants if case.input['vectors'] or row.id in WORD_VARIANTS]

    def prerequisites(self, case, variant):
        return kb.model_missing() if variant.id in ('vector', 'joined') else []

    def prepare(self, ctx, case):
        records = json.loads(CORPUS.read_text(encoding='utf-8'))['records']
        path = kb.build_statements(ctx.shared / 'records.sqlite3', [*records, *other_records(case.input['other'])])
        if case.input['vectors'] and not kb.model_missing():
            started = time.perf_counter()
            kb.Vectors(path, ctx.shared / 'vectors.sqlite3').build()
            (ctx.shared / 'vectors.json').write_text(json.dumps(time.perf_counter() - started))

    def setup(self, ctx, case, variant):
        kb.paths()
        import search_index

        path, method = ctx.shared / 'records.sqlite3', variant.id
        state = dict(db=kb.readonly(path), index=search_index)
        if method not in ('scan', 'vector'):
            place = search_index._cache_path(path)
            place.unlink(missing_ok=True)
            started = time.perf_counter()
            search_index.build_index(path)
            spent, size = time.perf_counter() - started, place.stat().st_size
        if method in ('vector', 'joined'):
            vectors, more = ctx.shared / 'vectors.sqlite3', json.loads((ctx.shared / 'vectors.json').read_text())
            spent, size = (spent + more, size + vectors.stat().st_size) if method == 'joined' else (more, vectors.stat().st_size)
            if method == 'joined':
                kb.vectors_on(path, vectors)
            else:
                state['vectors'] = kb.Vectors(path, vectors)
                state['vectors'].search('start')     # loads the model and the matrix
        if method != 'scan':
            ctx.observe('search.index_build_s', spent, method='perf_counter')
            ctx.observe('search.index_bytes', size, method='file size')
        else:
            for name in ('search.index_build_s', 'search.index_bytes'):
                ctx.missing(name, 'the scan uses no index', state='inapplicable')
        return state

    def run(self, ctx, case, variant, state):
        result = []
        for query in case.input['queries']:
            row = read(self.caller(variant.id, state, query['text']), 500 if variant.id not in ('product', 'joined') else 100)
            ctx.observe('work.queries', 1, method='counter of the suite')
            ctx.observe('work.pages', row['pages'], method='counter of the suite')
            result.append(dict(query_id=query['query_id'], **row))
        return result

    @staticmethod
    def caller(method, state, text):
        """Function (page size, offset) -> (identifiers, more records exist, stop)."""
        db = state['db']
        if method in ('vector', 'scan'):
            if method == 'vector':
                def rank(limit=None):
                    return [row[1] for row in state['vectors'].search(text)]
            else:
                def rank(limit=None):
                    words = text.lower().split()
                    return [row[0] for row in db.execute(
                        "SELECT s.statement_id FROM source_statement s WHERE " + ' AND '.join(
                            "instr(lower(s.statement_id||' '||s.statement_text||' '||coalesce(s.scope,'')||' '||coalesce((SELECT "
                            "group_concat(label,' ') FROM term_alias a WHERE a.statement_id=s.statement_id),'')),?)>0"
                            for _ in words) + ' ORDER BY s.statement_id', words)]
            found = []

            def page(size, offset):
                if not offset:
                    found[:] = rank()
                return found[offset:offset + size], offset + size < len(found), 'end'
            return page
        if method in ('product', 'joined'):
            seen = {}

            def page(size, offset):
                args = dict(term=text, page_size=size, offset=offset, **({'mode': 'hybrid'} if method == 'joined' else {}))
                try:
                    value = kb.product_search(db, args)
                except ValueError as error:
                    if not offset:
                        raise
                    return [], False, f'refused: {error}'
                following = value['page'].get('next_offset')
                seen[offset] = following
                more = bool(value['page']['has_more'] and following is not None and following > offset)
                complete = value['outcome'] == 'complete' and not (value['page']['has_more'] and not more)
                return [row['id'] for row in value['matches']], more, 'end' if complete else 'open'
            return page

        def page(size, offset):
            mode = {'words': 'auto', 'exact': 'exact', 'question': 'question'}[method]
            rows, value = state['index'].search(db, 'records', dict(term=text, mode=mode, page_size=size, offset=offset))
            return [row['id'] for row in rows], value['has_more'], 'end' if value['index'] == 'ready' else f'open: {value["index"]}'
        return page

    def score(self, ctx, case, variant, output):
        return score_rankings(case.expected, output)

    def cleanup(self, ctx, case, variant):
        if variant is not None and variant.id == 'joined':
            kb.vectors_off()


def score_rankings(expected, output):
    """Score of the rankings of several queries. Each query keeps its own failure record."""
    judged, failures, absent, unrelated, good, hits, relevant = [], [], 0, 0, 0, [0, 0], 0
    for row in output:
        qrels, order = expected[row['query_id']], row['order']
        value = kb.ranking(order, qrels)
        if value is None:
            unrelated += len(order[:PAGE])
            good += not order
            if order:
                failures.append(Failure('unsupported-claim', f'{row["query_id"]}: the search returns records for a subject that no '
                                        'record holds.', 'A reader can take an unrelated record as evidence.', expected=[],
                                        observed=order[:PAGE]))
            continue
        judged.append(value)
        relevant += len(qrels)
        hits[0] += len(set(order[:PAGE]) & set(qrels))
        hits[1] += len(set(order) & set(qrels))
        best = [ident for ident, level in qrels.items() if level == 2]
        absent += not order and row['stop'] == 'end'
        good += set(best) <= set(order[:PAGE])
        if not set(best) <= set(order[:PAGE]):
            failures.append(Failure(
                'false-absence' if not order and row['stop'] == 'end' else 'missing-evidence',
                f'{row["query_id"]}: a record that answers the query is not in the first {PAGE} records.',
                'The reader misses the evidence.', 'high', expected=best, observed=order[:PAGE]))
    rows = [kb.rate('outcome.correct_answers', good, len(output)),
            Observation('search.first_page_s', kb.percentile([row['first_s'] for row in output], 50), method='perf_counter'),
            Observation('search.complete_s', kb.percentile([row['complete_s'] for row in output], 50), method='perf_counter')]
    if judged:
        rows += [Observation('search.recall_at_10', sum(row['recall_at_10'] for row in judged) / len(judged), 'computed',
                             numerator=hits[0], denominator=relevant, method='mean over queries'),
                 Observation('search.ndcg', sum(row['ndcg'] for row in judged) / len(judged), 'computed', method='mean over queries'),
                 Observation('retrieval.reciprocal_rank', sum(row['recip_rank'] for row in judged) / len(judged), 'computed',
                             method='mean over queries'),
                 kb.rate('retrieval.recall', hits[1], relevant), Observation('search.false_absence', absent)]
    else:
        rows += [Observation('search.unrelated_records', unrelated)] + [
            Observation(name, None, 'inapplicable', 'no query of the case has a relevant record')
            for name in ('search.recall_at_10', 'search.ndcg', 'retrieval.reciprocal_rank')]
    return Score(not failures, 'correct' if not failures else 'partial' if good else 'wrong', rows, failures)


SUITES = [Search()]
